"""
Django user management views with detailed JSON logging.

This module contains all user-related views including:
- Registration (6-step process)
- Login (3-step process with 2FA)
- Profile management
- Account deletion
- 2FA settings
- Logout functionality
"""

# === Python Standard Library ===
from datetime import date, datetime
import logging
import uuid


# === Django Imports ===
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_backends, login, logout
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import EmailMultiAlternatives
from django.http import HttpResponseRedirect, JsonResponse, HttpResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.http import require_http_methods, require_POST
from django.core.exceptions import ValidationError

# === Project Models ===
from .models import CustomUser, TrustedDevice

# === Project Forms ===
from .forms import (
    RegisterStep1Form,
    RegisterStep2Form,
    RegisterStep3Form,
    RegisterStep4Form,
    RegisterStep5Form,
    CustomUserUpdateForm,
    LoginForm,
    Choose2FAMethodForm,
    Email2FAForm,
    TOTP2FAForm,
    EditProfileStep1Form,
    EditProfileStep2Form,
    EditProfileStep3Form,
    EditProfileStep4Form,
    EditProfileStep5Form,
    SimpleProfileEditForm,
    PersonalSettingsForm,
    PublicProfileForm,
    CustomPasswordResetForm,
    CustomSetPasswordForm,
    GeneralSettingsForm,
    PrivacySettingsForm,
    PreferencesSettingsForm,
    MediaSettingsForm,
    AdvancedSecurityForm,
)

# === Project Utils ===
from .utils import (
    calculate_age,
    can_resend_code,
    generate_email_code,
    get_location_from_ip,
    is_trusted_device,
    login_success,
    schedule_profile_picture_deletion,
    send_verification_email,
    get_changes_dict,
    get_user_agent,
    get_client_ip,
    get_user_from_session,
    send_2FA_email,
    initialize_login_session_data,
    get_login_step_progress,
    handle_resend_code_request,
    _calculate_time_until_resend,
    # 2FA Settings utility functions
    get_current_device_token,
    enhance_trusted_device_info,
    handle_2fa_cancel_operation,
    handle_enable_email_2fa,
    handle_verify_email_2fa,
    handle_resend_email_2fa_code,
    handle_enable_totp_2fa,
    handle_verify_totp_2fa,
    handle_disable_2fa_method,
    handle_remove_trusted_device,
    get_2fa_settings_context,
    # User Relationships utilities
    toggle_follow, 
    toggle_close_friend, 
    get_user_relationship_data,
    send_follow_request,
    handle_follow_request_response
)

from .utils import (
    handle_login_step_1_credentials as utils_handle_step_1,
    handle_login_step_2_2fa_choice as utils_handle_step_2,
    handle_login_step_3_2fa_verification_logic,
)


# === Project Constants ===
from .constants import (
    EMAIL_CODE_RESEND_DELAY_SECONDS,
    EMAIL_CODE_EXPIRY_SECONDS,
)


# === Project Validators ===
from .validators import UsernameValidator


# === Project Logs ===
from logs.utils import log_user_action_json

logger = logging.getLogger(__name__)

# =============================================================================
# DECORATORS
# =============================================================================


def redirect_authenticated_user(view_func):
    """
    Decorator to redirect authenticated users away from login/register pages.

    Args:
        view_func: The view function to decorate

    Returns:
        Wrapped function that redirects authenticated users
    """

    def wrapper(request, *args, **kwargs):
        if request.user.is_authenticated:
            messages.info(request, "You are already logged in.")
            return redirect("home")
        return view_func(request, *args, **kwargs)

    return wrapper


def redirect_not_authenticated_user(view_func):
    """
    Decorator to redirect non-authenticated users to login page.

    Args:
        view_func: The view function to decorate

    Returns:
        Wrapped function that redirects non-authenticated users
    """

    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            messages.error(request, "You need to be logged in to access this page.")
            return redirect("login")
        return view_func(request, *args, **kwargs)

    return wrapper


# =============================================================================
# REGISTRATION VIEWS
# =============================================================================


@redirect_authenticated_user
def register_view(request):
    """
    Main view for the 6-step registration process.

    This view dispatches to the appropriate step handler based on the current step.
    Steps:
    1. Email verification
    2. Email code verification
    3. Personal information
    4. Username selection
    5. Password creation
    6. Account summary and creation
    """
    if request.user.is_authenticated:
        return redirect("profile")

    # Get current step from POST or GET
    if request.method == "POST":
        step = request.POST.get("step", "1")

        # Handle previous button
        if "previous" in request.POST:
            prev_step = str(max(1, int(step) - 1))
            return handle_previous_step(request, prev_step)
    else:
        step = request.GET.get("step", "1")

    # Dispatch to appropriate step handler
    step_handlers = {
        "1": handle_step_1_email,
        "2": handle_step_2_verification,
        "3": handle_step_3_personal_info,
        "4": handle_step_4_username,
        "5": handle_step_5_password,
        "6": handle_step_6_final,
    }

    handler = step_handlers.get(step, handle_step_1_email)
    return handler(request)


@redirect_authenticated_user
def handle_previous_step(request, step):
    """
    Handle navigation to previous step in registration process.

    Args:
        request: HTTP request object
        step: Target step number

    Returns:
        Rendered template for the previous step
    """
    session_data = request.session.get("register_data", {})

    form_classes = {
        "1": RegisterStep1Form,
        "2": RegisterStep2Form,
        "3": RegisterStep3Form,
        "4": RegisterStep4Form,
        "5": RegisterStep5Form,
    }

    FormClass = form_classes.get(step, RegisterStep1Form)
    form = FormClass(initial=session_data)

    return render(
        request,
        "users/register.html",
        {
            "form": form,
            "step": step,
            "progress": int(step) * 100 // 6,
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_authenticated_user
def handle_step_1_email(request):
    """
    Step 1: Email verification.

    User enters email address and receives verification code.
    """
    session_data = request.session.get("register_data", {})

    if request.method == "POST":
        form = RegisterStep1Form(request.POST)
        if form.is_valid():
            email = form.cleaned_data["email"]

            # Check if email is already registered
            if CustomUser.objects.filter(email=email, is_active=True).exists():
                form.add_error("email", "An account with this email already exists.")
            else:
                # Clean up any existing temporary users with this email
                CustomUser.objects.filter(email=email, is_active=False).delete()

                # Generate and send verification code
                verification_code = generate_email_code()

                # Generate a unique temporary username

                temp_username = f"temp_{uuid.uuid4().hex[:8]}"

                # Ensure username uniqueness
                while CustomUser.objects.filter(username=temp_username).exists():
                    temp_username = f"temp_{uuid.uuid4().hex[:8]}"

                # Create temporary user in database for timeout management
                temp_user = CustomUser.objects.create(
                    email=email,
                    username=temp_username,  # Add temporary username
                    first_name="",  # Add empty first_name
                    last_name="",  # Add empty last_name
                    is_active=False,
                    email_verification_code=verification_code,  # Use email_verification_code for registration
                    verification_code_sent_at=timezone.now(),  # Use verification_code_sent_at for registration
                )

                # Store data temporarily
                session_data.update(
                    {
                        "email": email,
                        "verification_code": verification_code,
                        "code_sent_at": timezone.now().isoformat(),
                        "code_attempts": 0,
                    }
                )
                request.session["register_data"] = session_data

                # Send verification email
                success = send_verification_email(email, verification_code)

                if success:
                    messages.success(
                        request,
                        f"✅ Verification code sent to {email}. Please check your inbox and enter the 6-digit code on the next step.",
                    )
                    return HttpResponseRedirect(f"{reverse('register')}?step=2")
                else:
                    form.add_error("email", "Error sending email.")
    else:
        form = RegisterStep1Form(initial=session_data)

        # Add informational message about the verification process only on first visit
        if not session_data.get("info_message_shown"):
            # Mark that the message has been shown
            session_data["info_message_shown"] = True
            request.session["register_data"] = session_data

    return render(
        request,
        "users/register.html",
        {
            "form": form,
            "step": "1",
            "progress": 17,
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_authenticated_user
def handle_step_2_verification(request):
    """
    Step 2: Email code verification.

    User enters the verification code received by email.
    """
    session_data = request.session.get("register_data", {})

    if not session_data.get("email"):
        messages.error(request, "Session expired. Please try again.")
        return redirect("register")

    if request.method == "POST":
        form = RegisterStep2Form(request.POST)
        if form.is_valid():
            submitted_code = form.cleaned_data["verification_code"]
            stored_code = session_data.get("verification_code")
            code_sent_at = session_data.get("code_sent_at")
            attempts = session_data.get("code_attempts", 0)

            # Check attempts limit
            if attempts >= 3:
                form.add_error(
                    "verification_code",
                    "Too many attempts. Request a new code.",
                )
            else:
                # Check code expiration (10 minutes)
                if code_sent_at:
                    sent_time = datetime.fromisoformat(
                        code_sent_at.replace("Z", "+00:00")
                        if code_sent_at.endswith("Z")
                        else code_sent_at
                    )
                    if timezone.is_naive(sent_time):
                        sent_time = timezone.make_aware(sent_time)

                    if (
                        timezone.now() - sent_time
                    ).total_seconds() > EMAIL_CODE_EXPIRY_SECONDS:  # 10 minutes
                        form.add_error(
                            "verification_code",
                            "The code has expired. Request a new code.",
                        )
                    elif submitted_code == stored_code:
                        # Code verified successfully - clean up temporary user
                        try:
                            temp_user = CustomUser.objects.get(
                                email=session_data.get("email"), is_active=False
                            )
                            temp_user.delete()
                            print(
                                f"🗑️ Temporary user deleted for email: {session_data.get('email')}"
                            )
                        except CustomUser.DoesNotExist:
                            pass  # User already deleted or doesn't exist

                        session_data["email_verified"] = True
                        request.session["register_data"] = session_data
                        return HttpResponseRedirect(f"{reverse('register')}?step=3")
                    else:
                        attempts += 1
                        session_data["code_attempts"] = attempts
                        request.session["register_data"] = session_data
                        form.add_error(
                            "verification_code",
                            f"Incorrect code. {3-attempts} remaining attempt(s).",
                        )
                else:
                    form.add_error(
                        "verification_code", "Session error. Please try again."
                    )
    else:
        form = RegisterStep2Form()

    # Calculate remaining time for resend using database
    can_resend = True
    time_until_resend = 0

    # Check if we have a temporary user with verification_code_sent_at
    temp_user = None
    try:
        temp_user = CustomUser.objects.get(
            email=session_data.get("email"), is_active=False
        )
        if temp_user.verification_code_sent_at:  # Use correct field
            time_since_sent = timezone.now() - temp_user.verification_code_sent_at

            time_until_resend = max(
                0, EMAIL_CODE_RESEND_DELAY_SECONDS - time_since_sent.total_seconds()
            )
            can_resend = time_until_resend <= 0
    except CustomUser.DoesNotExist:
        pass

    # Add informational message about resending if user just arrived
    if not request.POST and can_resend:
        messages.info(
            request,
            "📧 Enter the 6-digit verification code sent to your email. Didn't receive it? You can request a new code below.",
        )

    return render(
        request,
        "users/register.html",
        {
            "form": form,
            "step": "2",
            "progress": 33,
            "can_resend": can_resend,
            "time_until_resend": int(time_until_resend),
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_authenticated_user
def handle_step_3_personal_info(request):
    """
    Step 3: Personal information collection.

    User provides first name, last name, and date of birth.
    """
    session_data = request.session.get("register_data", {})

    if not session_data.get("email_verified"):
        messages.error(request, "Please check your email first.")
        return HttpResponseRedirect(f"{reverse('register')}?step=2")

    if request.method == "POST":
        form = RegisterStep3Form(request.POST)
        if form.is_valid():
            # Check minimum age requirement
            birth_date = form.cleaned_data["date_of_birth"]
            age = calculate_age(birth_date)
            MINIMUM_AGE = 16

            if age < MINIMUM_AGE:
                form.add_error(
                    "date_of_birth",
                    f"You must be at least {MINIMUM_AGE} years old to create an account.",
                )
            else:
                session_data.update(
                    {
                        "first_name": form.cleaned_data["first_name"],
                        "last_name": form.cleaned_data["last_name"],
                        "date_of_birth": birth_date.isoformat(),
                    }
                )
                request.session["register_data"] = session_data
                return HttpResponseRedirect(f"{reverse('register')}?step=4")
    else:
        form = RegisterStep3Form(initial=session_data)

    return render(
        request,
        "users/register.html",
        {
            "form": form,
            "step": "3",
            "progress": 50,
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_authenticated_user
def handle_step_4_username(request):
    """
    Step 4: Username selection.

    User chooses a unique username for their account.
    """
    session_data = request.session.get("register_data", {})

    if not session_data.get("first_name"):
        messages.error(request, "Please complete the previous steps.")
        return HttpResponseRedirect(f"{reverse('register')}?step=3")

    if request.method == "POST":
        if request.POST.get("check_username"):
            # AJAX username verification
            username = request.POST.get("username", "").strip()
            is_available = not CustomUser.objects.filter(username=username).exists()
            return JsonResponse({"available": is_available})

        form = RegisterStep4Form(request.POST)
        if form.is_valid():
            username = form.cleaned_data["username"]
            # Convert to lowercase for consistency
            username = username.lower()

            if CustomUser.objects.filter(username=username).exists():
                form.add_error("username", "This username is already taken.")
            else:
                session_data["username"] = username
                request.session["register_data"] = session_data
                return HttpResponseRedirect(f"{reverse('register')}?step=5")
    else:
        form = RegisterStep4Form(initial=session_data)

    return render(
        request,
        "users/register.html",
        {
            "form": form,
            "step": "4",
            "progress": 67,
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_authenticated_user
def handle_step_5_password(request):
    """
    Step 5: Password creation.

    User creates and confirms their password.
    """
    session_data = request.session.get("register_data", {})

    if not session_data.get("username"):
        messages.error(request, "Please complete the previous steps.")
        return HttpResponseRedirect(f"{reverse('register')}?step=4")

    if request.method == "POST":
        form = RegisterStep5Form(request.POST)
        if form.is_valid():
            session_data.update(
                {
                    "password1": form.cleaned_data["password1"],
                    "password2": form.cleaned_data["password2"],
                }
            )
            request.session["register_data"] = session_data
            return HttpResponseRedirect(f"{reverse('register')}?step=6")
    else:
        form = RegisterStep5Form()

    return render(
        request,
        "users/register.html",
        {
            "form": form,
            "step": "5",
            "progress": 83,
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_authenticated_user
def handle_step_6_final(request):
    """
    Step 6: Account summary and creation.

    User reviews their information and creates their account.
    """
    session_data = request.session.get("register_data", {})

    if not session_data.get("password1"):
        messages.error(request, "Please complete the previous steps.")
        return HttpResponseRedirect(f"{reverse('register')}?step=5")

    if request.method == "POST":
        # Create the user account
        try:
            # Validate required session data
            required_fields = [
                "email",
                "username",
                "first_name",
                "last_name",
                "date_of_birth",
                "password1",
            ]
            missing_fields = [
                field for field in required_fields if not session_data.get(field)
            ]

            if missing_fields:
                messages.error(
                    request,
                    f"Missing required data: {', '.join(missing_fields)}. Please complete all steps.",
                )
                return HttpResponseRedirect(f"{reverse('register')}?step=1")

            # Validate date format
            try:
                date_of_birth = date.fromisoformat(session_data["date_of_birth"])
            except ValueError as e:
                messages.error(
                    request, f"Invalid date format: {session_data['date_of_birth']}"
                )
                return HttpResponseRedirect(f"{reverse('register')}?step=3")

            # Check if user already exists
            if CustomUser.objects.filter(email=session_data["email"]).exists():
                messages.error(request, "An account with this email already exists.")
                return HttpResponseRedirect(f"{reverse('register')}?step=1")

            if CustomUser.objects.filter(username=session_data["username"]).exists():
                messages.error(request, "This username is already taken.")
                return HttpResponseRedirect(f"{reverse('register')}?step=4")

            # Create the user
            user = CustomUser(
                email=session_data["email"],
                username=session_data["username"].lower(),  # Ensure lowercase
                first_name=session_data["first_name"],
                last_name=session_data["last_name"],
                date_of_birth=date_of_birth,
                is_email_verified=True,  # Already verified at step 2
            )
            user.set_password(session_data["password1"])

            # Log user creation
            ip = get_client_ip(request)
            user.ip_address = ip
            user.save()

            log_user_action_json(
                user=user,
                action="register",
                request=request,
                ip_address=ip,
                extra_info={"impacted_user_id": user.id},
            )

            # Clean session data
            request.session.pop("register_data", None)

            # Automatically log in user
            user.backend = (
                f"{get_backends()[0].__module__}.{get_backends()[0].__class__.__name__}"
            )
            login(request, user)

            user.is_online = True
            user.last_login_date = timezone.now()
            user.save()

            messages.success(
                request, f"Account created successfully! Welcome {user.first_name}"
            )
            return redirect("profile")

        except Exception as e:
            # Log the detailed error for debugging
            import logging

            logger = logging.getLogger(__name__)
            logger.error(f"Error creating account: {str(e)}", exc_info=True)

            # Provide more specific error messages
            if (
                "UNIQUE constraint failed" in str(e)
                or "duplicate key" in str(e).lower()
            ):
                if "email" in str(e).lower():
                    messages.error(
                        request, "An account with this email already exists."
                    )
                elif "username" in str(e).lower():
                    messages.error(request, "This username is already taken.")
                else:
                    messages.error(
                        request,
                        "Account creation failed due to duplicate data. Please try again.",
                    )
            elif "NOT NULL constraint failed" in str(e):
                messages.error(
                    request, "Missing required information. Please complete all steps."
                )
            elif "database" in str(e).lower() or "connection" in str(e).lower():
                messages.error(
                    request, "Database connection error. Please try again later."
                )
            else:
                messages.error(
                    request, f"Error creating account: {str(e)}. Please try again."
                )

            return HttpResponseRedirect(f"{reverse('register')}?step=5")

    return render(
        request,
        "users/register.html",
        {
            "form": None,
            "step": "6",
            "progress": 100,
            "session_data": session_data,
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_authenticated_user
def resend_verification_code_view(request):
    """
    View to resend verification code for registration.

    Handles POST requests to resend verification codes with proper timing controls.
    """
    if request.method != "POST":
        return redirect(f"{reverse('register')}?step=2")

    session_data = request.session.get("register_data", {})
    email = session_data.get("email")

    if not email:
        messages.error(request, "Session expired.")
        return redirect("register")

    # Check timing using database instead of session
    can_resend = True
    try:
        temp_user = CustomUser.objects.get(email=email, is_active=False)
        if temp_user.verification_code_sent_at:  # Use correct field
            delta = timezone.now() - temp_user.verification_code_sent_at

            if delta.total_seconds() < EMAIL_CODE_RESEND_DELAY_SECONDS:
                remaining_time = int(
                    EMAIL_CODE_RESEND_DELAY_SECONDS - delta.total_seconds()
                )
                messages.warning(
                    request,
                    f"⏳ Please wait {remaining_time} seconds before requesting a new code. This helps prevent spam.",
                )
                return redirect(f"{reverse('register')}?step=2")
    except CustomUser.DoesNotExist:
        pass

    # Generate and send new code
    new_code = generate_email_code()

    # Update both session and database
    session_data.update(
        {
            "verification_code": new_code,
            "code_sent_at": timezone.now().isoformat(),
            "code_attempts": 0,
        }
    )
    request.session["register_data"] = session_data

    # Delete old temporary user and create new one
    try:
        old_temp_user = CustomUser.objects.get(email=email, is_active=False)
        old_temp_user.delete()
        print(f"🗑️ Old temporary user deleted for resend: {email}")
    except CustomUser.DoesNotExist:
        pass

    # Create new temporary user with new code
    import uuid

    temp_username = f"temp_{uuid.uuid4().hex[:8]}"
    while CustomUser.objects.filter(username=temp_username).exists():
        temp_username = f"temp_{uuid.uuid4().hex[:8]}"

    temp_user = CustomUser.objects.create(
        email=email,
        username=temp_username,
        first_name="",
        last_name="",
        is_active=False,
        email_verification_code=new_code,
        verification_code_sent_at=timezone.now(),
    )

    if send_verification_email(email, new_code):
        messages.success(
            request,
            f"✅ New verification code sent to {email}. Please check your inbox and spam folder.",
        )
        # Use redirect() instead of HttpResponseRedirect() to ensure messages are preserved
        return redirect(f"{reverse('register')}?step=2")
    else:
        messages.error(request, "❌ Error sending verification code. Please try again.")
        return redirect(f"{reverse('register')}?step=2")


# ========= AJAX VIEWS =========
@require_POST
def check_username_availability(request):
    """
    AJAX view to check username availability in real time.

    Returns JSON response with availability status and message.
    """
    username = request.POST.get("username", "").strip()
    validator = UsernameValidator()

    if not username:
        return JsonResponse({"available": False, "message": "Username required"})

    try:
        # Use the same validator as the forms (converts to lowercase)
        validator.validate(username)
    except ValidationError as e:
        return JsonResponse({"available": False, "message": str(e)})

    # Check availability (case-insensitive)
    # The validator already converted username to lowercase
    is_available = not CustomUser.objects.filter(username__iexact=username).exists()

    return JsonResponse(
        {
            "available": is_available,
            "message": "Available" if is_available else "Already taken",
        }
    )


# =============================================================================
# LOGIN VIEWS
# =============================================================================


@redirect_authenticated_user
def login_view(request):
    """
    Main view for the 3-step login process.

    This view dispatches to the appropriate step handler based on the current step.
    Steps:
    1. Credentials validation (email/username + password)
    2. 2FA method choice (if both methods enabled)
    3. 2FA verification (email code or TOTP)
    """
    if request.user.is_authenticated:
        return redirect("profile")

    # Get current step from POST, session, or default to login
    if request.method == "POST":
        step = request.POST.get("step", "login")

        # Handle previous button
        if "previous" in request.POST:
            prev_step = get_previous_login_step(step)
            return handle_previous_login_step(request, prev_step)
    else:
        # Check session first, then fallback to GET parameter for backward compatibility
        step = request.session.get(
            "current_login_step", request.GET.get("step", "login")
        )

    # Dispatch to appropriate step handler
    step_handlers = {
        "login": handle_login_step_1_credentials,
        "choose_2fa": handle_login_step_2_2fa_choice,
        "email_2fa": handle_login_step_3_2fa_verification,
        "totp_2fa": handle_login_step_3_2fa_verification,
    }

    handler = step_handlers.get(step, handle_login_step_1_credentials)
    return handler(request)


@redirect_authenticated_user
def handle_previous_login_step(request, step):
    """
    Handle navigation to previous step in login process.

    Args:
        request: HTTP request object
        step: Target step name

    Returns:
        Rendered template for the previous step
    """
    session_data = request.session.get("login_data", {})

    # Update session with the previous step
    request.session["current_login_step"] = step

    form_classes = {
        "login": LoginForm,
        "choose_2fa": Choose2FAMethodForm,
        "email_2fa": Email2FAForm,
        "totp_2fa": TOTP2FAForm,
    }

    FormClass = form_classes.get(step, LoginForm)
    form = FormClass(initial=session_data)

    response = render(
        request,
        "users/login.html",
        {
            "form": form,
            "step": step,
            "progress": get_login_step_progress(step),
            "user": get_user_from_session(request) if step != "login" else None,
            "can_resend": (
                can_resend_code(session_data)
                if step in ["email_2fa", "totp_2fa"]
                else None
            ),
            "time_until_resend": (
                _calculate_time_until_resend(session_data)
                if step in ["email_2fa", "totp_2fa"]
                else 0
            ),
        },
    )

    # Add headers to prevent caching and avoid reload warnings
    response["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"

    return response


@redirect_authenticated_user
def handle_login_step_1_credentials(request):
    """
    Step 1: Credentials validation.

    User enters email/username and password for authentication.
    """
    if request.method == "POST":
        success, user, error_message = utils_handle_step_1(request)

        if success:
            # Check if 2FA is required
            if user.email_2fa_enabled or user.totp_enabled:
                # Check if this is a trusted device
                if is_trusted_device(request, user):
                    # Trusted device - proceed directly to login
                    return handle_login_success(request, user)

                # Not a trusted device - proceed with 2FA
                # Initialize session data
                initialize_login_session_data(request, user)

                # If both methods are enabled, go to choice step
                if user.email_2fa_enabled and user.totp_enabled:
                    # Store step in session instead of URL parameter
                    request.session["current_login_step"] = "choose_2fa"
                    return redirect("login")

                # If only email 2FA is enabled
                elif user.email_2fa_enabled:
                    code = generate_email_code()
                    user.email_2fa_code = code
                    user.email_2fa_sent_at = timezone.now()
                    user.save()

                    # Initialize session data and set the chosen 2FA method
                    session_data = initialize_login_session_data(request, user, code)
                    session_data["chosen_2fa_method"] = "email"
                    request.session["login_data"] = session_data

                    # Store step in session instead of URL parameter
                    request.session["current_login_step"] = "email_2fa"

                    success = send_2FA_email(user, code)

                    if success:
                        messages.success(
                            request,
                            "A verification code has been sent to your email address.",
                        )
                    else:
                        messages.error(request, "Error sending verification code.")

                    return redirect("login")

                # If only TOTP is enabled
                elif user.totp_enabled:
                    # Initialize session data and set the chosen 2FA method
                    session_data = initialize_login_session_data(request, user)
                    session_data["chosen_2fa_method"] = "totp"
                    request.session["login_data"] = session_data

                    # Store step in session instead of URL parameter
                    request.session["current_login_step"] = "totp_2fa"

                    return redirect("login")

            # No 2FA required, proceed to login
            return handle_login_success(request, user)
        else:
            form = LoginForm(request.POST)
            # Add error to the email field for proper display
            form.add_error("email", error_message)
            # Also add a general error message for better visibility
            messages.error(request, error_message)
    else:
        form = LoginForm()

    response = render(
        request,
        "users/login.html",
        {"form": form, "step": "login", "progress": get_login_step_progress("login")},
    )

    # Add headers to prevent caching and avoid reload warnings
    response["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"

    return response


@redirect_authenticated_user
def handle_login_step_2_2fa_choice(request):
    """
    Step 2: 2FA method choice.

    User chooses between email and TOTP 2FA methods (if both enabled).
    """
    session_data = request.session.get("login_data", {})
    user_id = session_data.get("user_id")

    if not user_id:
        messages.error(request, "Session expired. Please try again.")
        return redirect("login")

    try:
        user = CustomUser.objects.get(pk=user_id)
    except CustomUser.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")

    if request.method == "POST":
        success, user, error_message = utils_handle_step_2(request)

        if success:
            method = request.POST.get("twofa_method")

            if method == "email":
                code = generate_email_code()
                user.email_2fa_code = code
                user.email_2fa_sent_at = timezone.now()
                user.save()

                session_data = request.session.get("login_data", {})
                session_data.update(
                    {
                        "verification_code": code,
                        "code_sent_at": timezone.now().isoformat(),
                        "code_attempts": 0,
                    }
                )
                request.session["login_data"] = session_data

                success = send_2FA_email(user, code)
                if success:
                    messages.success(request, "Verification code sent to your email.")
                else:
                    messages.error(request, "Error sending verification code.")

                request.session["current_login_step"] = "email_2fa"
                return redirect(f"{reverse('login')}?step=email_2fa")


            elif method == "totp":
                request.session["current_login_step"] = "totp_2fa"
                return redirect(f"{reverse('login')}?step=totp_2fa")

        else:
            form = Choose2FAMethodForm(request.POST)
            form.add_error("twofa_method", error_message)
            messages.error(request, error_message)
    else:
        form = Choose2FAMethodForm()

    return render(
        request,
        "users/login.html",
        {
            "form": form,
            "step": "choose_2fa",
            "progress": get_login_step_progress("choose_2fa"),
            "user": user,
        },
    )


@redirect_authenticated_user
def handle_login_step_3_2fa_verification(request):
    """
    Step 3: 2FA verification.

    User enters verification code (email or TOTP) to complete login.
    """
    session_data = request.session.get("login_data", {})
    user_id = session_data.get("user_id")
    chosen_method = session_data.get("chosen_2fa_method")

    if not user_id:
        messages.error(request, "Session expired. Please try again.")
        return redirect("login")

    try:
        user = CustomUser.objects.get(pk=user_id)
    except CustomUser.DoesNotExist:
        messages.error(request, "User not found.")
        return redirect("login")

    # Handle resend code request
    if request.method == "POST" and request.POST.get("resend_code"):
        success, message = handle_resend_code_request(
            request, session_data, user, "email"
        )

        # Check if this is an AJAX request
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            if success:
                return JsonResponse({"success": True, "message": message})
            else:
                return JsonResponse({"success": False, "message": message}, status=400)
        else:
            if success:
                messages.success(request, message)
            else:
                messages.error(request, message)

            # Return to the same step with updated form
            FormClass = Email2FAForm if chosen_method == "email" else TOTP2FAForm
            form = FormClass()

            return render(
                request,
                "users/login.html",
                {
                    "form": form,
                    "step": "email_2fa" if chosen_method == "email" else "totp_2fa",
                    "progress": get_login_step_progress(
                        "email_2fa" if chosen_method == "email" else "totp_2fa"
                    ),
                    "user": user,
                    "can_resend": can_resend_code(session_data),
                    "time_until_resend": _calculate_time_until_resend(session_data),
                    "email_code_resend_delay": EMAIL_CODE_RESEND_DELAY_SECONDS,
                },
            )

    if request.method == "POST":
        success, user, error_message = handle_login_step_3_2fa_verification_logic(
            request
        )

        if success:
            return handle_login_success(request, user)
        else:
            FormClass = Email2FAForm if chosen_method == "email" else TOTP2FAForm
            form = FormClass(request.POST)
            form.add_error("twofa_code", error_message)
            messages.error(request, error_message)
    else:
        FormClass = Email2FAForm if chosen_method == "email" else TOTP2FAForm
        form = FormClass()

    return render(
        request,
        "users/login.html",
        {
            "form": form,
            "step": "email_2fa" if chosen_method == "email" else "totp_2fa",
            "progress": get_login_step_progress(
                "email_2fa" if chosen_method == "email" else "totp_2fa"
            ),
            "user": user,
            "can_resend": can_resend_code(session_data),
            "time_until_resend": _calculate_time_until_resend(session_data),
            "email_code_resend_delay": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


def handle_login_success(request, user):
    """
    Handle successful login completion.

    Args:
        request: HTTP request object
        user: Authenticated user object

    Returns:
        Redirect to appropriate page after successful login
    """
    ip = get_client_ip(request)
    user_agent = get_user_agent(request)
    location = get_location_from_ip(ip)
    remember_device = request.session.get("remember_device", False)

    # Handle remember device setting
    if remember_device:
        request.session.set_expiry(1209600)  # 2 weeks
    else:
        request.session.set_expiry(0)  # Session expires when browser closes

    # Check if it's a trusted device
    if (user.email_2fa_enabled or user.totp_enabled) and is_trusted_device(
        request, user
    ):
        return login_success(
            request,
            user,
            ip,
            user_agent,
            location,
            twofa_method="trusted_device",
            remember_device=remember_device,
        )

    # Regular login success
    return login_success(
        request=request,
        user=user,
        ip=ip,
        user_agent=user_agent,
        location=location,
        twofa_method=None,
        remember_device=remember_device,
    )


def get_previous_login_step(current_step):
    """
    Get the previous step in the login process.

    Args:
        current_step: Current step name

    Returns:
        Previous step name
    """
    step_sequence = {
        "choose_2fa": "login",
        "email_2fa": "choose_2fa",
        "totp_2fa": "choose_2fa",
    }
    return step_sequence.get(current_step, "login")


# =============================================================================
# LOGOUT VIEWS
# =============================================================================


def logout_view(request):
    """
    Handle user logout.

    Logs the logout action and redirects to login page.
    """
    if request.user.is_authenticated:
        user = request.user
        user.is_online = False
        user.save()

        ip = get_client_ip(request)
        user_agent = get_user_agent(request)
        location = get_location_from_ip(ip)
        log_user_action_json(
            user=user,
            action="logout",
            request=request,
            extra_info={
                "impacted_user_id": user.id,
            },
        )

    logout(request)
    return redirect("login")


# =============================================================================
# ACCOUNT MANAGEMENT VIEWS
# =============================================================================


@redirect_not_authenticated_user
def profile_view(request):
    """
    User profile management view.

    Allows users to view and update their profile information.
    """
    user = request.user
    if request.method == "POST":
        form = CustomUserUpdateForm(request.POST, request.FILES, instance=user)
        if form.is_valid():
            old_data = CustomUser.objects.get(pk=user.pk)

            # Handle profile picture deletion
            if form.cleaned_data.get("profile_picture") and old_data.profile_picture:
                schedule_profile_picture_deletion(old_data.profile_picture.path)

            form.save()

            # Log profile update
            ip = get_client_ip(request)
            user_agent = get_user_agent(request)
            location = get_location_from_ip(ip)

            changes = get_changes_dict(old_data, user, form.changed_data)
            log_user_action_json(
                user=user,
                action="profile_update",
                request=request,
                ip_address=ip,
                extra_info={
                    "impacted_user_id": user.id,
                    "changes": changes,
                },
            )

            messages.success(request, "Profile updated successfully!")
            return redirect("profile")
    else:
        form = CustomUserUpdateForm(instance=user)

    return render(
        request,
        "users/profile.html",
        {
            "form": form,
            "user": user,
        },
    )


@redirect_not_authenticated_user
@require_http_methods(["GET", "POST"])
def delete_account_view(request):
    """
    Account deletion view.

    Handles account deletion with confirmation and logging.
    """
    user = request.user

    if request.method == "POST":
        password = request.POST.get("password")
        if user.check_password(password):
            # Log account deletion
            ip = get_client_ip(request)
            user_agent = get_user_agent(request)
            location = get_location_from_ip(ip)

            log_user_action_json(
                user=user,
                action="account_deletion",
                request=request,
                ip_address=ip,
                extra_info={
                    "impacted_user_id": user.id,
                },
            )

            # Delete the user account
            user.delete()
            logout(request)
            messages.success(request, "Your account has been deleted successfully.")
            return redirect("login")
        else:
            messages.error(request, "Incorrect password.")
            return render(request, "users/delete_account_confirm.html")

    return render(request, "users/delete_account_confirm.html")


# =============================================================================
# 2FA SETTINGS VIEWS
# =============================================================================


@redirect_not_authenticated_user
def twofa_settings_view(request):
    """
    2FA settings management view.

    Allows users to enable/disable 2FA methods and manage trusted devices.
    """
    user = request.user
    trusted_devices = TrustedDevice.objects.filter(user=user).order_by("-created_at")
    step = request.GET.get("step", "initial")

    # Get current device token and enhance device information
    current_device_token = get_current_device_token(request, user)
    for device in trusted_devices:
        enhance_trusted_device_info(device, current_device_token)

    # Get base context
    context = get_2fa_settings_context(user, trusted_devices, step)

    if request.method == "POST":
        action = request.POST.get("action")

        # Handle different actions
        if action == "cancel":
            return handle_2fa_cancel_operation(user, step)

        elif action == "enable_email":
            return handle_enable_email_2fa_action(request, user)

        elif action == "verify_email_code":
            return handle_verify_email_2fa_action(request, user)

        elif action == "resend_email_code":
            return handle_resend_email_2fa_action(request, user)

        elif action == "enable_totp":
            return handle_enable_totp_2fa_action(request, user, context)

        elif action == "verify_totp":
            return handle_verify_totp_2fa_action(request, user)

        elif action == "disable_email":
            return handle_disable_2fa_action(request, user, "email")

        elif action == "disable_totp":
            return handle_disable_2fa_action(request, user, "totp")

        elif action in ["remove_trusted_device", "revoke_device"]:
            return handle_remove_trusted_device_action(
                request, user, current_device_token
            )

    return render(request, "users/2fa_settings.html", context)


def handle_enable_email_2fa_action(request, user):
    """Handle enabling email 2FA action."""
    password = request.POST.get("password")
    success, redirect_url, error_message = handle_enable_email_2fa(user, password)

    if not success:
        messages.error(request, error_message)
        return render(request, "personal_settings.html", {"step": "initial", "error": error_message})

    messages.success(request, "Verification code sent to your email. Please check your inbox.")
    return render(request, "users/personal_settings.html", {"step": "verify_email_code"})

def handle_verify_email_2fa_action(request, user):
    """Handle email 2FA verification action."""
    code = request.POST.get("email_code")
    success, error_message = handle_verify_email_2fa(user, code)

    if success:
        messages.success(request, "Email 2FA enabled successfully!")
        # Return to security category with success
        return render(request, "users/personal_settings.html", {"step": "initial"})
    else:
        messages.error(request, error_message)
        # Return to security category with verification step
        return render(request, "users/personal_settings.html", {"step": "verify_email_code"})


def handle_resend_email_2fa_action(request, user):
    """Handle resending email 2FA code action."""
    success, redirect_url, error_message = handle_resend_email_2fa_code(user)

    if success:
        messages.success(
            request, error_message
        )  # error_message contains success message here
        return render(request, "users/personal_settings.html", {"step": "verify_email_code"})
    else:
        messages.error(request, error_message)
        return render(request, "users/personal_settings.html", {"step": "verify_email_code"})


def handle_enable_totp_2fa_action(request, user, context):
    """Handle enabling TOTP 2FA action."""
    password = request.POST.get("password")
    success, context_data, error_message = handle_enable_totp_2fa(user, password)

    if not success:
        messages.error(request, error_message)
        # Return to security category with error
        return render(request, "users/personal_settings.html", {"step": "initial", "error": error_message})

    # Success - return to security category with TOTP setup step
    messages.success(request, "TOTP 2FA setup initiated. Please scan the QR code.")
    return render(request, "users/personal_settings.html", {"step": "verify_totp", **context_data})


def handle_verify_totp_2fa_action(request, user):
    """Handle TOTP 2FA verification action."""
    code = request.POST.get("totp_code")  # Changed from "code" to "totp_code"
    success, error_message = handle_verify_totp_2fa(user, code)

    if success:
        messages.success(request, "TOTP 2FA enabled successfully!")
        # Return to security category with success
        return render(request, "users/personal_settings.html", {"step": "initial"})
    else:
        messages.error(request, error_message)
        # Return to security category with TOTP setup step
        return render(request, "users/personal_settings.html", {"step": "verify_totp"})


def handle_disable_2fa_action(request, user, method):
    """Handle disabling 2FA methods action."""
    password = request.POST.get("password")
    success, message = handle_disable_2fa_method(user, password, method)

    if success:
        messages.success(request, message)
        return render(request, "users/personal_settings.html", {"step": "initial"})
    else:
        messages.error(request, message)
        return render(request, "users/personal_settings.html", {"step": "initial"})


def handle_remove_trusted_device_action(request, user, current_device_token):
    """Handle removing trusted device action."""
    device_id = request.POST.get("device_id") or request.POST.get("revoke_device_id")
    success, is_current_device, error_message = handle_remove_trusted_device(
        user, device_id, current_device_token
    )

    if not success:
        messages.error(request, error_message)
        # Return to security category with error
        return render(request, "users/personal_settings.html", {"step": "initial", "error": error_message})

    if is_current_device:
        messages.success(request, "Current trusted device removed successfully!")
        return render(request, "users/personal_settings.html", {"step": "initial"})
    else:
        messages.success(request, "Trusted device removed successfully!")
        # Return to security category with success
        return render(request, "users/personal_settings.html", {"step": "initial"})


# ========= AJAX VIEWS =========


@require_POST
def resend_2fa_code_view(request):
    """
    AJAX view to resend 2FA code.

    Handles POST requests to resend 2FA codes with proper timing controls.
    """
    session_data = request.session.get("login_data", {})
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request method."}, status=400)

    user = get_user_from_session(request)
    if not user:
        return JsonResponse({"error": "Session expired."}, status=401)

    if not can_resend_code(session_data):
        messages.warning(request, "Wait 2 minutes before requesting a new code.")
        return JsonResponse(
            {"error": "Cannot resend code within 2 minutes."}, status=403
        )

    new_code = generate_email_code()
    session_data.update(
        {
            "2fa_code": new_code,
            "code_sent_at": timezone.now().isoformat(),
        }
    )
    request.session["login_data"] = session_data

    if send_2FA_email(user, new_code):
        return JsonResponse({"success": True, "message": "New code sent successfully."})
    else:
        return JsonResponse(
            {"success": False, "message": "Error sending code."}, status=500
        )


# =============================================================================
# PROFILE EDITING VIEWS
# =============================================================================


@redirect_not_authenticated_user
def edit_profile_view(request):
    """
    Main view for the 5-step profile editing process.

    This view dispatches to the appropriate step handler based on the current step.
    Steps:
    1. New email verification (if email changed)
    2. Email code verification
    3. Personal information update
    4. Username change (optional)
    5. Password change (optional) and confirmation
    """
    user = request.user

    # Get current step from POST or GET
    if request.method == "POST":
        step = request.POST.get("step", "1")

        # Handle previous button
        if "previous" in request.POST:
            prev_step = str(max(1, int(step) - 1))
            return handle_edit_profile_previous_step(request, prev_step)
    else:
        step = request.GET.get("step", "1")

    # Dispatch to appropriate step handler
    step_handlers = {
        "1": handle_edit_profile_step_1_email,
        "2": handle_edit_profile_step_2_verification,
        "3": handle_edit_profile_step_3_personal_info,
        "4": handle_edit_profile_step_4_username,
        "5": handle_edit_profile_step_5_password,
    }

    handler = step_handlers.get(step, handle_edit_profile_step_1_email)
    return handler(request)


@redirect_not_authenticated_user
def handle_edit_profile_previous_step(request, step):
    """
    Handle navigation to previous step in profile editing process.

    Args:
        request: HTTP request object
        step: Target step number

    Returns:
        Rendered template for the previous step
    """
    session_data = request.session.get("edit_profile_data", {})
    user = request.user

    form_classes = {
        "1": EditProfileStep1Form,
        "2": EditProfileStep2Form,
        "3": EditProfileStep3Form,
        "4": EditProfileStep4Form,
        "5": EditProfileStep5Form,
    }

    FormClass = form_classes.get(step, EditProfileStep1Form)

    # Pre-populate form with current user data
    if step == "1":
        form = FormClass(initial={"email": session_data.get("new_email", user.email)})
    elif step == "3":
        form = FormClass(
            initial={
                "first_name": session_data.get("first_name", user.first_name),
                "last_name": session_data.get("last_name", user.last_name),
                "date_of_birth": session_data.get("date_of_birth", user.date_of_birth),
                "bio": session_data.get("bio", user.bio),
                "is_private": session_data.get("is_private", user.is_private),
            }
        )
    elif step == "4":
        form = FormClass(
            initial={"username": session_data.get("username", user.username)}
        )
    else:
        form = FormClass()

    return render(
        request,
        "users/edit_profile.html",
        {
            "form": form,
            "step": step,
            "progress": int(step) * 20,
            "current_user": user,
            "new_email": session_data.get("new_email"),
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_not_authenticated_user
def handle_edit_profile_step_1_email(request):
    """
    Step 1: New email verification.

    User enters new email address and receives verification code.
    """
    user = request.user
    session_data = request.session.get("edit_profile_data", {})

    if request.method == "POST":
        form = EditProfileStep1Form(request.POST)
        if form.is_valid():
            new_email = form.cleaned_data["email"]

            # Check if email is the same as current
            if new_email.lower() == user.email.lower():
                # No email change, skip to step 3
                session_data["new_email"] = new_email
                session_data["email_verified"] = True
                request.session["edit_profile_data"] = session_data
                return HttpResponseRedirect(f"{reverse('edit_profile')}?step=3")

            # Check if email is already registered by another user
            if (
                CustomUser.objects.filter(email=new_email, is_active=True)
                .exclude(pk=user.pk)
                .exists()
            ):
                form.add_error("email", "An account with this email already exists.")
            else:
                # Generate and send verification code
                verification_code = generate_email_code()

                # Store data temporarily
                session_data.update(
                    {
                        "new_email": new_email,
                        "verification_code": verification_code,
                        "code_sent_at": timezone.now().isoformat(),
                        "code_attempts": 0,
                    }
                )
                request.session["edit_profile_data"] = session_data

                # Send verification email
                success = send_verification_email(new_email, verification_code)

                if success:
                    messages.success(
                        request,
                        f"✅ Verification code sent to {new_email}. Please check your inbox and enter the 6-digit code on the next step.",
                    )
                    return HttpResponseRedirect(f"{reverse('edit_profile')}?step=2")
                else:
                    form.add_error("email", "Error sending email.")
    else:
        form = EditProfileStep1Form(initial={"email": user.email})

    return render(
        request,
        "users/edit_profile.html",
        {
            "form": form,
            "step": "1",
            "progress": 20,
            "current_user": user,
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_not_authenticated_user
def handle_edit_profile_step_2_verification(request):
    """
    Step 2: Email code verification.

    User enters the verification code received by email.
    """
    user = request.user
    session_data = request.session.get("edit_profile_data", {})

    if not session_data.get("new_email"):
        messages.error(request, "Session expired. Please try again.")
        return redirect("edit_profile")

    if request.method == "POST":
        form = EditProfileStep2Form(request.POST)
        if form.is_valid():
            submitted_code = form.cleaned_data["verification_code"]
            stored_code = session_data.get("verification_code")
            code_sent_at = session_data.get("code_sent_at")
            attempts = session_data.get("code_attempts", 0)

            # Check attempts limit
            if attempts >= 3:
                form.add_error(
                    "verification_code",
                    "Too many attempts. Request a new code.",
                )
            else:
                # Check code expiration (10 minutes)
                if code_sent_at:
                    sent_time = datetime.fromisoformat(
                        code_sent_at.replace("Z", "+00:00")
                        if code_sent_at.endswith("Z")
                        else code_sent_at
                    )
                    if timezone.is_naive(sent_time):
                        sent_time = timezone.make_aware(sent_time)

                    if (
                        timezone.now() - sent_time
                    ).total_seconds() > EMAIL_CODE_EXPIRY_SECONDS:
                        form.add_error(
                            "verification_code",
                            "The code has expired. Request a new code.",
                        )
                    elif submitted_code == stored_code:
                        # Code verified successfully
                        session_data["email_verified"] = True
                        request.session["edit_profile_data"] = session_data
                        return HttpResponseRedirect(f"{reverse('edit_profile')}?step=3")
                    else:
                        attempts += 1
                        session_data["code_attempts"] = attempts
                        request.session["edit_profile_data"] = session_data
                        form.add_error(
                            "verification_code",
                            f"Incorrect code. {3-attempts} remaining attempt(s).",
                        )
                else:
                    form.add_error(
                        "verification_code", "Session error. Please try again."
                    )
    else:
        form = EditProfileStep2Form()

    # Calculate remaining time for resend
    can_resend = True
    time_until_resend = 0

    if session_data.get("code_sent_at"):
        sent_time = datetime.fromisoformat(
            session_data["code_sent_at"].replace("Z", "+00:00")
            if session_data["code_sent_at"].endswith("Z")
            else session_data["code_sent_at"]
        )
        if timezone.is_naive(sent_time):
            sent_time = timezone.make_aware(sent_time)

        delta = timezone.now() - sent_time
        if delta.total_seconds() < EMAIL_CODE_RESEND_DELAY_SECONDS:
            time_until_resend = int(
                EMAIL_CODE_RESEND_DELAY_SECONDS - delta.total_seconds()
            )
            can_resend = False
        else:
            can_resend = True

    return render(
        request,
        "users/edit_profile.html",
        {
            "form": form,
            "step": "2",
            "progress": 40,
            "current_user": user,
            "new_email": session_data.get("new_email"),
            "can_resend": can_resend,
            "time_until_resend": int(time_until_resend),
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_not_authenticated_user
def handle_edit_profile_step_3_personal_info(request):
    """
    Step 3: Personal information update.

    User updates first name, last name, date of birth, bio, privacy settings, and profile picture.
    """
    user = request.user
    session_data = request.session.get("edit_profile_data", {})

    if not session_data.get("email_verified"):
        messages.error(request, "Please verify your email first.")
        return HttpResponseRedirect(f"{reverse('edit_profile')}?step=1")

    if request.method == "POST":
        form = EditProfileStep3Form(request.POST, request.FILES)
        if form.is_valid():
            # Check minimum age requirement
            birth_date = form.cleaned_data["date_of_birth"]
            age = calculate_age(birth_date)
            MINIMUM_AGE = 16

            if age < MINIMUM_AGE:
                form.add_error(
                    "date_of_birth",
                    f"You must be at least {MINIMUM_AGE} years old.",
                )
            else:
                session_data.update(
                    {
                        "first_name": form.cleaned_data["first_name"],
                        "last_name": form.cleaned_data["last_name"],
                        "date_of_birth": birth_date.isoformat(),
                        "bio": form.cleaned_data["bio"],
                        "is_private": form.cleaned_data["is_private"],
                    }
                )

                # Handle profile picture
                if form.cleaned_data.get("profile_picture"):
                    session_data["profile_picture"] = form.cleaned_data[
                        "profile_picture"
                    ]

                request.session["edit_profile_data"] = session_data
                return HttpResponseRedirect(f"{reverse('edit_profile')}?step=4")
    else:
        form = EditProfileStep3Form(
            initial={
                "first_name": user.first_name,
                "last_name": user.last_name,
                "date_of_birth": user.date_of_birth,
                "bio": user.bio,
                "is_private": user.is_private,
            }
        )

    return render(
        request,
        "users/edit_profile.html",
        {
            "form": form,
            "step": "3",
            "progress": 60,
            "current_user": user,
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_not_authenticated_user
def handle_edit_profile_step_4_username(request):
    """
    Step 4: Username change (optional).

    User can choose to change their username or keep the current one.
    """
    user = request.user
    session_data = request.session.get("edit_profile_data", {})

    if not session_data.get("first_name"):
        messages.error(request, "Please complete the previous steps.")
        return HttpResponseRedirect(f"{reverse('edit_profile')}?step=3")

    if request.method == "POST":
        if request.POST.get("check_username"):
            # AJAX username verification
            username = request.POST.get("username", "").strip()
            is_available = (
                not CustomUser.objects.filter(username=username)
                .exclude(pk=user.pk)
                .exists()
            )
            return JsonResponse({"available": is_available})

        form = EditProfileStep4Form(request.POST)
        if form.is_valid():
            username = form.cleaned_data["username"]
            # Convert to lowercase for consistency
            username = username.lower()

            # Check if username is the same as current
            if username == user.username.lower():
                # No username change
                session_data["username"] = user.username
            else:
                # Check if new username is available
                if (
                    CustomUser.objects.filter(username=username)
                    .exclude(pk=user.pk)
                    .exists()
                ):
                    form.add_error("username", "This username is already taken.")
                else:
                    session_data["username"] = username

            if not form.errors:
                request.session["edit_profile_data"] = session_data
                return HttpResponseRedirect(f"{reverse('edit_profile')}?step=5")
    else:
        form = EditProfileStep4Form(initial={"username": user.username})

    return render(
        request,
        "users/edit_profile.html",
        {
            "form": form,
            "step": "4",
            "progress": 80,
            "current_user": user,
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_not_authenticated_user
def handle_edit_profile_step_5_password(request):
    """
    Step 5: Password change (optional) and confirmation.

    User confirms current password and optionally sets a new one.
    """
    user = request.user
    session_data = request.session.get("edit_profile_data", {})

    if not session_data.get("username"):
        messages.error(request, "Please complete the previous steps.")
        return HttpResponseRedirect(f"{reverse('edit_profile')}?step=4")

    if request.method == "POST":
        form = EditProfileStep5Form(request.POST)
        if form.is_valid():
            current_password = form.cleaned_data["current_password"]
            new_password = form.cleaned_data.get("password1")

            # Verify current password
            if not user.check_password(current_password):
                form.add_error("current_password", "Incorrect current password.")
            else:
                # Store password change if provided
                if new_password:
                    session_data["new_password"] = new_password

                # Save all changes to the user
                try:
                    # Update email if changed
                    if session_data.get("new_email") and session_data.get(
                        "email_verified"
                    ):
                        user.email = session_data["new_email"]
                        user.is_email_verified = True

                    # Update other fields
                    user.first_name = session_data["first_name"]
                    user.last_name = session_data["last_name"]
                    user.date_of_birth = date.fromisoformat(
                        session_data["date_of_birth"]
                    )
                    user.bio = session_data.get("bio", "")
                    user.is_private = session_data.get("is_private", False)
                    user.username = session_data["username"]

                    # Update password if changed
                    if session_data.get("new_password"):
                        user.set_password(session_data["new_password"])

                    # Handle profile picture
                    if session_data.get("profile_picture"):
                        # Delete old profile picture if it exists
                        if user.profile_picture:
                            schedule_profile_picture_deletion(user.profile_picture.path)
                        user.profile_picture = session_data["profile_picture"]

                    user.save()

                    # Log profile update
                    ip = get_client_ip(request)
                    user_agent = get_user_agent(request)
                    location = get_location_from_ip(ip)

                    log_user_action_json(
                        user=user,
                        action="profile_update",
                        request=request,
                        ip_address=ip,
                        extra_info={
                            "impacted_user_id": user.id,
                            "changes": "Profile updated through multi-step form",
                        },
                    )

                    # Clean session data
                    request.session.pop("edit_profile_data", None)

                    messages.success(request, "Profile updated successfully!")
                    return redirect("profile")

                except Exception as e:
                    messages.error(request, f"Error updating profile: {str(e)}")
                    return HttpResponseRedirect(f"{reverse('edit_profile')}?step=5")
    else:
        form = EditProfileStep5Form()

    return render(
        request,
        "users/edit_profile.html",
        {
            "form": form,
            "step": "5",
            "progress": 100,
            "current_user": user,
            "EMAIL_CODE_RESEND_DELAY_SECONDS": EMAIL_CODE_RESEND_DELAY_SECONDS,
        },
    )


@redirect_not_authenticated_user
def resend_profile_verification_code_view(request):
    """
    View to resend verification code for profile editing.

    Handles POST requests to resend verification codes with proper timing controls.
    """
    if request.method != "POST":
        return redirect(f"{reverse('edit_profile')}?step=2")

    user = request.user
    session_data = request.session.get("edit_profile_data", {})
    new_email = session_data.get("new_email")

    if not new_email:
        messages.error(request, "Session expired.")
        return redirect("edit_profile")

    # Check timing
    can_resend = True
    if session_data.get("code_sent_at"):
        sent_time = datetime.fromisoformat(
            session_data["code_sent_at"].replace("Z", "+00:00")
            if session_data["code_sent_at"].endswith("Z")
            else session_data["code_sent_at"]
        )
        if timezone.is_naive(sent_time):
            sent_time = timezone.make_aware(sent_time)

        delta = timezone.now() - sent_time
        if delta.total_seconds() < EMAIL_CODE_RESEND_DELAY_SECONDS:
            remaining_time = int(
                EMAIL_CODE_RESEND_DELAY_SECONDS - delta.total_seconds()
            )
            messages.warning(
                request,
                f"⏳ Please wait {remaining_time} seconds before requesting a new code. This helps prevent spam.",
            )
            return redirect(f"{reverse('edit_profile')}?step=2")

    # Generate and send new code
    new_code = generate_email_code()

    # Update session data
    session_data.update(
        {
            "verification_code": new_code,
            "code_sent_at": timezone.now().isoformat(),
            "code_attempts": 0,
        }
    )
    request.session["edit_profile_data"] = session_data

    if send_verification_email(new_email, new_code):
        messages.success(
            request,
            f"✅ New verification code sent to {new_email}. Please check your inbox and spam folder.",
        )
        return redirect(f"{reverse('edit_profile')}?step=2")
    else:
        messages.error(request, "❌ Error sending verification code. Please try again.")
        return redirect(f"{reverse('edit_profile')}?step=2")


# =============================================================================
# SIMPLE PROFILE EDITING VIEW
# =============================================================================


@redirect_not_authenticated_user
def edit_profile_simple_view(request):
    """
    Simple profile editing view - all fields in one page.

    Similar to Instagram's approach: simple, intuitive, with real-time validation.
    """
    user = request.user

    if request.method == "POST":
        form = SimpleProfileEditForm(request.POST, request.FILES, instance=user)
        if form.is_valid():
            try:
                # Check if email changed and needs verification
                old_email = user.email
                new_email = form.cleaned_data["email"]
                email_changed = new_email.lower() != old_email.lower()

                # Check if password is being changed
                current_password = form.cleaned_data.get("current_password")
                new_password = form.cleaned_data.get("password1")
                password_changed = bool(new_password)

                # Verify current password if changing password
                if password_changed and not user.check_password(current_password):
                    form.add_error("current_password", "Incorrect current password.")
                    return render(
                        request, "users/edit_profile_simple.html", {"form": form}
                    )

                # Handle email change
                if email_changed:
                    # For now, we'll allow email change without verification
                    # In production, you might want to implement email verification here
                    user.email = new_email
                    user.is_email_verified = True
                    messages.success(request, f"Email updated to {new_email}")

                # Handle password change
                if password_changed:
                    user.set_password(new_password)
                    messages.success(request, "Password updated successfully")

                # Handle profile picture change
                if form.cleaned_data.get("profile_picture"):
                    # Delete old profile picture if it exists
                    if user.profile_picture:
                        schedule_profile_picture_deletion(user.profile_picture.path)
                    user.profile_picture = form.cleaned_data["profile_picture"]

                # Update other fields
                user.first_name = form.cleaned_data["first_name"]
                user.last_name = form.cleaned_data["last_name"]
                user.date_of_birth = form.cleaned_data["date_of_birth"]
                user.bio = form.cleaned_data.get("bio", "")
                user.is_private = form.cleaned_data.get("is_private", False)
                user.username = form.cleaned_data["username"]

                user.save()

                # Log profile update
                ip = get_client_ip(request)
                user_agent = get_user_agent(request)
                location = get_location_from_ip(ip)

                log_user_action_json(
                    user=user,
                    action="profile_update_simple",
                    request=request,
                    ip_address=ip,
                    extra_info={
                        "impacted_user_id": user.id,
                        "changes": {
                            "email_changed": email_changed,
                            "password_changed": password_changed,
                            "profile_picture_changed": bool(
                                form.cleaned_data.get("profile_picture")
                            ),
                        },
                    },
                )

                messages.success(request, "Profile updated successfully!")
                return redirect("profile")

            except Exception as e:
                messages.error(request, f"Error updating profile: {str(e)}")
                return render(request, "users/edit_profile_simple.html", {"form": form})
    else:
        form = SimpleProfileEditForm(instance=user)

    return render(request, "users/edit_profile_simple.html", {"form": form})


# =============================================================================
# SEPARATED PROFILE VIEWS
# =============================================================================


@redirect_not_authenticated_user
def personal_settings_view(request):
    """
    View for personal/private settings and 2FA management.

    Handles email, password, date of birth, privacy settings, and all 2FA operations.
    """
    user = request.user
    trusted_devices = TrustedDevice.objects.filter(user=user).order_by("-created_at")
    step = request.GET.get("step", "initial")

    # Get current device token and enhance device information
    current_device_token = get_current_device_token(request, user)
    for device in trusted_devices:
        enhance_trusted_device_info(device, current_device_token)

    # Get base context for 2FA
    context = get_2fa_settings_context(user, trusted_devices, step)

    if request.method == "POST":
        action = request.POST.get("action")

        # Handle 2FA actions first
        if action in [
            "enable_email",
            "disable_email",
            "verify_email_code",
            "resend_email_code",
            "enable_totp",
            "verify_totp",
            "disable_totp",
            "cancel",
            "remove_trusted_device",
            "revoke_device",
        ]:

            # Handle different 2FA actions
            if action == "cancel":
                return handle_2fa_cancel_operation(user, step)

            elif action == "enable_email":
                return handle_enable_email_2fa_action(request, user)

            elif action == "verify_email_code":
                return handle_verify_email_2fa_action(request, user)

            elif action == "resend_email_code":
                return handle_resend_email_2fa_action(request, user)

            elif action == "enable_totp":
                return handle_enable_totp_2fa_action(request, user, context)

            elif action == "verify_totp":
                return handle_verify_totp_2fa_action(request, user)

            elif action == "disable_email":
                return handle_disable_2fa_action(request, user, "email")

            elif action == "disable_totp":
                return handle_disable_2fa_action(request, user, "totp")

            elif action in ["remove_trusted_device", "revoke_device"]:
                return handle_remove_trusted_device_action(
                    request, user, current_device_token
                )

        # Handle personal settings form submission
        else:
            form = PersonalSettingsForm(request.POST, instance=user)
            if form.is_valid():
                try:
                    # Check if email changed
                    old_email = user.email
                    new_email = form.cleaned_data["email"]
                    email_changed = new_email.lower() != old_email.lower()

                    # Check if password is being changed
                    current_password = form.cleaned_data.get("current_password")
                    new_password = form.cleaned_data.get("password1")
                    password_changed = bool(new_password)

                    # Verify current password if changing password
                    if password_changed and not user.check_password(current_password):
                        form.add_error(
                            "current_password", "Incorrect current password."
                        )
                        context["form"] = form
                        return render(request, "users/personal_settings.html", context)

                    # Handle email change
                    if email_changed:
                        # For now, we'll allow email change without verification
                        # In production, you might want to implement email verification here
                        user.email = new_email
                        user.is_email_verified = True
                        messages.success(request, f"Email updated to {new_email}")

                    # Handle password change
                    if password_changed:
                        user.set_password(new_password)
                        messages.success(request, "Password updated successfully")

                    # Update other fields
                    user.date_of_birth = form.cleaned_data["date_of_birth"]
                    user.is_private = form.cleaned_data.get("is_private", False)

                    user.save()

                    # Log settings update
                    ip = get_client_ip(request)
                    user_agent = get_user_agent(request)
                    location = get_location_from_ip(ip)

                    log_user_action_json(
                        user=user,
                        action="personal_settings_update",
                        request=request,
                        ip_address=ip,
                        extra_info={
                            "impacted_user_id": user.id,
                            "changes": {
                                "email_changed": email_changed,
                                "password_changed": password_changed,
                                "date_of_birth_changed": True,
                                "privacy_changed": True,
                            },
                        },
                    )

                    messages.success(request, "Personal settings updated successfully!")
                    return redirect("personal_settings")

                except Exception as e:
                    messages.error(
                        request, f"Error updating personal settings: {str(e)}"
                    )
                    context["form"] = form
                    return render(request, "users/personal_settings.html", context)
            else:
                context["form"] = form
                return render(request, "users/personal_settings.html", context)
    else:
        # GET request - initialize form
        form = PersonalSettingsForm(instance=user)
        context["form"] = form

    return render(request, "users/personal_settings.html", context)


@redirect_not_authenticated_user
def public_profile_view(request):
    """
    View for public profile information.

    Handles name, username, bio, and profile picture.
    """
    user = request.user

    if request.method == "POST":
        form = PublicProfileForm(request.POST, request.FILES, instance=user)
        if form.is_valid():
            try:
                # Handle profile picture change
                if form.cleaned_data.get("profile_picture"):
                    # Delete old profile picture if it exists
                    if user.profile_picture:
                        schedule_profile_picture_deletion(user.profile_picture.path)
                    user.profile_picture = form.cleaned_data["profile_picture"]

                # Update other fields
                user.first_name = form.cleaned_data["first_name"]
                user.last_name = form.cleaned_data["last_name"]
                user.username = form.cleaned_data["username"]
                user.bio = form.cleaned_data.get("bio", "")

                user.save()

                # Log profile update
                ip = get_client_ip(request)
                user_agent = get_user_agent(request)
                location = get_location_from_ip(ip)

                log_user_action_json(
                    user=user,
                    action="public_profile_update",
                    request=request,
                    ip_address=ip,
                    extra_info={
                        "impacted_user_id": user.id,
                        "changes": {
                            "name_changed": True,
                            "username_changed": True,
                            "bio_changed": True,
                            "profile_picture_changed": bool(
                                form.cleaned_data.get("profile_picture")
                            ),
                        },
                    },
                )

                messages.success(request, "Public profile updated successfully!")
                return redirect("profile")

            except Exception as e:
                messages.error(request, f"Error updating public profile: {str(e)}")
                return render(request, "users/public_profile.html", {"form": form})
    else:
        form = PublicProfileForm(instance=user)

    return render(request, "users/public_profile.html", {"form": form})


# =============================================================================
# CUSTOM PASSWORD RESET VIEWS (Bypass Sites framework issues)
# =============================================================================


def custom_password_reset_view(request):
    """
    Custom password reset view that bypasses Sites framework issues.
    """
    if request.method == "POST":
        form = CustomPasswordResetForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data["email"]
            try:
                # Find user by email
                user = CustomUser.objects.get(email=email)

                # Generate token and UID
                uid = urlsafe_base64_encode(force_bytes(user.pk))
                token = default_token_generator.make_token(user)

                # Build reset URL manually (bypass Sites framework)
                reset_url = request.build_absolute_uri(
                    reverse(
                        "password_reset_confirm",
                        kwargs={"uidb64": uid, "token": token},
                    )
                )

                # Send email manually using HTML template
                subject = "Reset Your Shuttrly Password"

                # Prepare context for the email template
                context = {
                    "protocol": request.scheme,
                    "domain": request.get_host(),
                    "uid": uid,
                    "token": token,
                }

                # Render the HTML email template
                html_message = render_to_string(
                    "emails/password_reset_email.html", context
                )

                # Create plain text version as fallback
                plain_message = f"""
Hello,

You're receiving this email because you requested a password reset for your Shuttrly account.

Please click the link below to reset your password:

{reset_url}

This link will expire in 24 hours for security reasons.

If you didn't request this password reset, please ignore this email.

Best regards,
The Shuttrly Team
                """

                # Send email with both HTML and plain text versions
                email = EmailMultiAlternatives(
                    subject=subject,
                    body=plain_message,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=[email],
                )
                email.attach_alternative(html_message, "text/html")
                email.send(fail_silently=False)

                return redirect("password_reset_done")

            except CustomUser.DoesNotExist:
                # Don't reveal if email exists or not (security)
                pass

            # Always redirect to done page for security
            return redirect("password_reset_done")
    else:
        form = CustomPasswordResetForm()

    return render(request, "reset-password/password_reset.html", {"form": form})


def custom_password_reset_done_view(request):
    """
    Custom password reset done view.
    """
    return render(request, "reset-password/password_reset_done.html")


def custom_password_reset_confirm_view(request, uidb64, token):
    """
    Custom password reset confirm view.
    """
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = CustomUser.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, CustomUser.DoesNotExist):
        user = None

    if user is not None and default_token_generator.check_token(user, token):
        if request.method == "POST":
            form = CustomSetPasswordForm(user, request.POST)
            if form.is_valid():
                form.save()
                return redirect("password_reset_complete")
        else:
            form = CustomSetPasswordForm(user)

        return render(
            request,
            "reset-password/password_reset_confirm.html",
            {"form": form, "validlink": True},
        )
    else:
        return render(
            request, "reset-password/password_reset_confirm.html", {"validlink": False}
        )


def custom_password_reset_complete_view(request):
    """
    Custom password reset complete view.
    """
    return render(request, "reset-password/password_reset_complete.html")


def public_user_profile_view(request, username):
    """
    Display public profile of a user by username.

    This view shows public information about a user including:
    - Username
    - Profile picture
    - Bio (if public)
    - Join date
    - Online status (if public)

    Args:
        request: HTTP request object
        username: Username of the user whose profile to display

    Returns:
        Rendered template with user profile data or 404 if user not found
    """
    try:
        # Get user by username, excluding anonymized users
        user = CustomUser.objects.get(
            username=username, is_anonymized=False, is_active=True
        )

        # Check if user profile is private
        is_private_profile = user.is_private
        can_edit = (
            hasattr(request, "user")
            and request.user
            and request.user.is_authenticated
            and request.user == user
        )
        
        # Check if current user can see the full profile
        can_see_full_profile = False
        
        if can_edit:
            # Profile owner can always see full profile
            can_see_full_profile = True
        elif not is_private_profile:
            # Public profiles are visible to everyone
            can_see_full_profile = True
        elif request.user.is_authenticated:
            # For private profiles, check if current user is following
            can_see_full_profile = user.can_see_profile(request.user)
        
        # Check if follow request has been sent (for private profiles)
        follow_request_sent = False
        if not can_see_full_profile and is_private_profile and request.user.is_authenticated:
            try:
                from users.models import FollowRequest
                follow_request = FollowRequest.objects.filter(
                    from_user=request.user,
                    to_user=user
                ).first()
                follow_request_sent = follow_request and follow_request.status == 'pending'
            except ImportError:
                follow_request_sent = False
            


        # Get user posts if they can see full profile
        user_posts = []
        if can_see_full_profile:
            try:
                from posts.models import Post
                user_posts = Post.objects.filter(
                    author=user,
                    visibility='public'
                ).select_related('author', 'content_type').prefetch_related('photos')[:12]  # Limit to 12 posts for performance
            except ImportError:
                user_posts = []

        # Prepare context data
        context = {
            "profile_user": user,
            "is_private": is_private_profile,
            "username": username,
            "can_edit": can_edit,
            "can_see_full_profile": can_see_full_profile,
            "show_limited_info": is_private_profile and not can_see_full_profile,
            "follow_request_sent": follow_request_sent,
            "user_posts": user_posts,
        }

        return render(request, "users/public_profile.html", context)

    except CustomUser.DoesNotExist:
        # Return 404 if user doesn't exist
        return render(
            request,
            "users/public_profile.html",
            {
                "profile_user": None,
                "is_private": False,
                "username": username,
                "user_not_found": True,
            },
        )


# =============================================================================
# SETTINGS DASHBOARD VIEWS
# =============================================================================


@redirect_not_authenticated_user
def settings_dashboard_view(request):
    """
    Main settings dashboard view with category navigation.

    This view serves as the main entry point for user settings,
    displaying the navigation sidebar and loading the default category.
    """
    user = request.user

    # Get category from query parameters or default to general
    default_category = request.GET.get("category", "general")

    # Get trusted devices for security category
    trusted_devices = TrustedDevice.objects.filter(user=user).order_by("-created_at")
    current_device_token = get_current_device_token(request, user)
    for device in trusted_devices:
        enhance_trusted_device_info(device, current_device_token)

    # Get 2FA context for security category
    step = request.GET.get("step", "initial")
    context = get_2fa_settings_context(user, trusted_devices, step)

    # Add user and default category to context
    context.update(
        {
            "user": user,
            "current_category": default_category,
            "trusted_devices": trusted_devices,
        }
    )

    return render(request, "users/settings_dashboard.html", context)


@redirect_not_authenticated_user
def settings_category_view(request, category, step_override=None):
    """
    HTMX view to load category content dynamically.

    Args:
        request: HTTP request object
        category: Category name to load (general, security, profile, media, preferences, advanced_security)
        step_override: Optional step override for security category

    Returns:
        Rendered template fragment for the specified category
    """
    # Check if this is a direct browser request (not HTMX)
    # If so, redirect to the dashboard with the category parameter
    if not request.headers.get("HX-Request"):
        return redirect(f"{reverse('settings_dashboard_root')}?category={category}")

    user = request.user

    # Define category configurations
    category_configs = {
        "general": {
            "title": "General Information",
            "icon": "fas fa-user",
            "subtitle": "Email, date of birth, basic information",
            "form_class": GeneralSettingsForm,
            "template": "users/settings_categories/general.html",
        },
        "security": {
            "title": "Privacy & Security",
            "icon": "fas fa-shield-alt",
            "subtitle": "2FA, passwords, trusted devices",
            "form_class": PrivacySettingsForm,
            "template": "users/settings_categories/security.html",
        },
        "profile": {
            "title": "Public Profile",
            "icon": "fas fa-id-card",
            "subtitle": "Name, bio, visibility settings",
            "form_class": PublicProfileForm,
            "template": "users/settings_categories/profile.html",
        },
        "media": {
            "title": "Media",
            "icon": "fas fa-image",
            "subtitle": "Profile photos, uploads",
            "form_class": MediaSettingsForm,
            "template": "users/settings_categories/media.html",
        },
        "preferences": {
            "title": "Preferences",
            "icon": "fas fa-cog",
            "subtitle": "Notifications, language, timezone",
            "form_class": PreferencesSettingsForm,
            "template": "users/settings_categories/preferences.html",
        },
        "advanced_security": {
            "title": "Advanced Security",
            "icon": "fas fa-lock",
            "subtitle": "Active sessions, connection history",
            "form_class": AdvancedSecurityForm,
            "template": "users/settings_categories/advanced_security.html",
        },
    }

    # Get category configuration
    config = category_configs.get(category)
    if not config:
        return HttpResponse("Category not found", status=404)

    # Initialize form
    if config["form_class"]:
        if hasattr(config["form_class"], "Meta") and hasattr(
            config["form_class"].Meta, "model"
        ):
            # ModelForm
            form = config["form_class"](instance=user)
        else:
            # Regular Form
            form = config["form_class"]()
    else:
        form = None

    # Get additional context for specific categories
    context = {
        "user": user,
        "form": form,
        "category": category,
        "category_config": config,
    }

    # Add specific context for security category
    if category == "security":
        trusted_devices = TrustedDevice.objects.filter(user=user).order_by(
            "-created_at"
        )
        current_device_token = get_current_device_token(request, user)
        for device in trusted_devices:
            enhance_trusted_device_info(device, current_device_token)

        # Use step_override if provided, otherwise get from request
        step = (
            step_override
            if step_override is not None
            else request.GET.get("step", "initial")
        )
        security_context = get_2fa_settings_context(user, trusted_devices, step)
        context.update(security_context)
        context["trusted_devices"] = trusted_devices

    return render(request, config["template"], context)


@redirect_not_authenticated_user
def settings_save_view(request, category):
    """
    HTMX view to save category settings.

    Args:
        request: HTTP request object
        category: Category name being saved

    Returns:
        HTML response with updated content and success/error messages
    """
    user = request.user

    if request.method != "POST":
        return HttpResponse("Invalid request method", status=405)

    # Define category save handlers
    category_handlers = {
        "general": handle_general_settings_save,
        "security": handle_security_settings_save,
        "profile": handle_profile_settings_save,
        "media": handle_media_settings_save,
        "preferences": handle_preferences_settings_save,
        "advanced_security": handle_advanced_security_save,
    }

    handler = category_handlers.get(category)
    if not handler:
        return HttpResponse("Category not found", status=404)

    try:
        success, message, data = handler(request, user)

        if success:
            # Add success message to Django messages framework for regular requests
            messages.success(request, message)

            # For HTMX requests, we need to include the message directly in the response
            if request.headers.get("HX-Request"):
                # Create a custom response with the message included
                if category == "security" and data and isinstance(data, dict):
                    step = data.get("step", "initial")
                    response = settings_category_view(
                        request, category, step_override=step
                    )
                else:
                    response = settings_category_view(request, category)

                # Add the success message to the response content
                content = response.content.decode("utf-8")
                message_html = f"""
                <div class="alert alert-success alert-dismissible fade show" role="alert" style="position: fixed; top: 20px; right: 20px; z-index: 9999; min-width: 300px; max-width: 500px; box-shadow: 0 4px 12px rgba(0,0,0,0.15); border: none; border-radius: 8px;">
                    <i class="fas fa-check-circle"></i>
                    {message}
                    <button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>
                </div>
                {content}
                """
                return HttpResponse(message_html, content_type="text/html")
            else:
                # Regular request - use Django messages
                if category == "security" and data and isinstance(data, dict):
                    step = data.get("step", "initial")
                    return settings_category_view(request, category, step_override=step)
                return settings_category_view(request, category)
        else:
            # Add error message to Django messages framework for regular requests
            messages.error(request, message)

            # For HTMX requests, we need to include the message directly in the response
            if request.headers.get("HX-Request"):
                # Create a custom response with the message included
                if category == "security" and data and isinstance(data, dict):
                    step = data.get("step", "initial")
                    response = settings_category_view(
                        request, category, step_override=step
                    )
                else:
                    response = settings_category_view(request, category)

                # Add the error message to the response content
                content = response.content.decode("utf-8")
                message_html = f"""
                <div class="alert alert-danger alert-dismissible fade show" role="alert" style="position: fixed; top: 20px; right: 20px; z-index: 9999; min-width: 300px; max-width: 500px; box-shadow: 0 4px 12px rgba(0,0,0,0.15); border: none; border-radius: 8px;">
                    <i class="fas fa-exclamation-circle"></i>
                    {message}
                    <button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>
                </div>
                {content}
                """
                return HttpResponse(message_html, content_type="text/html")
            else:
                # Regular request - use Django messages
                if category == "security" and data and isinstance(data, dict):
                    step = data.get("step", "initial")
                    return settings_category_view(request, category, step_override=step)
                return settings_category_view(request, category)

    except Exception as e:
        error_message = f"An error occurred: {str(e)}"
        messages.error(request, error_message)

        # For HTMX requests, include error message directly
        if request.headers.get("HX-Request"):
            response = settings_category_view(request, category)
            content = response.content.decode("utf-8")
            message_html = f"""
            <div class="alert alert-danger alert-dismissible fade show" role="alert" style="position: fixed; top: 20px; right: 20px; z-index: 9999; min-width: 300px; max-width: 500px; box-shadow: 0 4px 12px rgba(0,0,0,0.15); border: none; border-radius: 8px;">
                <i class="fas fa-exclamation-circle"></i>
                {error_message}
                <button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>
            </div>
            {content}
            """
            return HttpResponse(message_html, content_type="text/html")

        return settings_category_view(request, category)


def handle_general_settings_save(request, user):
    """Handle saving general settings (email, password, date of birth)."""
    form = GeneralSettingsForm(request.POST, instance=user)

    if form.is_valid():
        try:
            # Check if email changed
            old_email = user.email
            new_email = form.cleaned_data["email"]
            email_changed = new_email.lower() != old_email.lower()

            # Check if password is being changed
            current_password = form.cleaned_data.get("current_password")
            new_password = form.cleaned_data.get("password1")
            password_changed = bool(new_password)

            # Verify current password if changing password
            if password_changed and not user.check_password(current_password):
                return False, "Incorrect current password.", None

            # Handle email change
            if email_changed:
                user.email = new_email
                user.is_email_verified = True

            # Handle password change
            if password_changed:
                user.set_password(new_password)

            # Update other fields
            user.date_of_birth = form.cleaned_data["date_of_birth"]
            user.save()

            # Log settings update
            ip = get_client_ip(request)
            user_agent = get_user_agent(request)
            location = get_location_from_ip(ip)

            log_user_action_json(
                user=user,
                action="general_settings_update",
                request=request,
                ip_address=ip,
                extra_info={
                    "impacted_user_id": user.id,
                    "changes": {
                        "email_changed": email_changed,
                        "password_changed": password_changed,
                        "date_of_birth_changed": True,
                    },
                },
            )

            return (
                True,
                "General settings updated successfully!",
                {
                    "email_changed": email_changed,
                    "password_changed": password_changed,
                },
            )

        except Exception as e:
            return False, f"Error updating settings: {str(e)}", None
    else:
        errors = []
        for field, field_errors in form.errors.items():
            for error in field_errors:
                errors.append(f"{field}: {error}")
        return False, f"Validation errors: {'; '.join(errors)}", None


def handle_security_settings_save(request, user):
    """Handle saving security settings (privacy, 2FA)."""
    action = request.POST.get("action")

    if action:
        # Handle 2FA actions
        if action == "enable_email":
            return handle_enable_email_2fa_action(request, user)
        elif action == "verify_email_code":
            return handle_verify_email_2fa_action(request, user)
        elif action == "resend_email_code":
            return handle_resend_email_2fa_action(request, user)
        elif action == "enable_totp":
            return handle_enable_totp_2fa_action(request, user, {})
        elif action == "verify_totp":
            return handle_verify_totp_2fa_action(request, user)
        elif action == "disable_email":
            return handle_disable_2fa_action(request, user, "email")
        elif action == "disable_totp":
            return handle_disable_2fa_action(request, user, "totp")
        elif action in ["remove_trusted_device", "revoke_device"]:
            current_device_token = get_current_device_token(request, user)
            return handle_remove_trusted_device_action(
                request, user, current_device_token
            )
        elif action == "cancel":
            return handle_2fa_cancel_operation(user, request.GET.get("step", "initial"))

    # Handle privacy settings
    form = PrivacySettingsForm(request.POST, instance=user)
    if form.is_valid():
        try:
            old_is_private = user.is_private
            user.is_private = form.cleaned_data["is_private"]
            user.save()

            # Log privacy change
            if old_is_private != user.is_private:
                ip = get_client_ip(request)
                log_user_action_json(
                    user=user,
                    action="privacy_settings_update",
                    request=request,
                    ip_address=ip,
                    extra_info={
                        "impacted_user_id": user.id,
                        "changes": {
                            "privacy_changed": True,
                            "new_privacy_setting": user.is_private,
                        },
                    },
                )

            return (
                True,
                "Privacy settings updated successfully!",
                {"privacy_changed": True},
            )

        except Exception as e:
            return False, f"Error updating privacy settings: {str(e)}", None
    else:
        return False, "Invalid form data", None


def handle_profile_settings_save(request, user):
    """Handle saving profile settings (name, username, bio, profile picture)."""
    form = PublicProfileForm(request.POST, request.FILES, instance=user)

    if form.is_valid():
        try:
            # Handle profile picture change
            if form.cleaned_data.get("profile_picture"):
                if user.profile_picture:
                    schedule_profile_picture_deletion(user.profile_picture.path)
                user.profile_picture = form.cleaned_data["profile_picture"]

            # Update other fields
            user.first_name = form.cleaned_data["first_name"]
            user.last_name = form.cleaned_data["last_name"]
            user.username = form.cleaned_data["username"]
            user.bio = form.cleaned_data.get("bio", "")

            user.save()

            # Log profile update
            ip = get_client_ip(request)
            user_agent = get_user_agent(request)
            location = get_location_from_ip(ip)

            log_user_action_json(
                user=user,
                action="update_profile",
                request=request,
                ip_address=ip,
                extra_info={
                    "impacted_user_id": user.id,
                    "changes": {
                        "name_changed": True,
                        "username_changed": True,
                        "bio_changed": True,
                        "profile_picture_changed": bool(
                            form.cleaned_data.get("profile_picture")
                        ),
                    },
                },
            )

            return (
                True,
                "Profile settings updated successfully!",
                {"profile_updated": True},
            )

        except Exception as e:
            return False, f"Error updating profile: {str(e)}", None
    else:
        errors = []
        for field, field_errors in form.errors.items():
            for error in field_errors:
                errors.append(f"{field}: {error}")
        return False, f"Validation errors: {'; '.join(errors)}", None


def handle_media_settings_save(request, user):
    """Handle saving media settings (profile picture)."""
    form = MediaSettingsForm(request.POST, request.FILES, instance=user)

    if form.is_valid():
        try:
            # Handle profile picture change
            if form.cleaned_data.get("profile_picture"):
                if user.profile_picture:
                    schedule_profile_picture_deletion(user.profile_picture.path)
                user.profile_picture = form.cleaned_data["profile_picture"]
                user.save()

                # Log media update
                ip = get_client_ip(request)
                log_user_action_json(
                    user=user,
                    action="media_settings_update",
                    request=request,
                    ip_address=ip,
                    extra_info={
                        "impacted_user_id": user.id,
                        "changes": {
                            "profile_picture_changed": True,
                        },
                    },
                )

                return (
                    True,
                    "Profile picture updated successfully!",
                    {"picture_updated": True},
                )
            else:
                return False, "No profile picture provided", None

        except Exception as e:
            return False, f"Error updating profile picture: {str(e)}", None
    else:
        return False, "Invalid form data", None


def handle_preferences_settings_save(request, user):
    """Handle saving preferences settings."""
    form = PreferencesSettingsForm(request.POST)

    if form.is_valid():
        try:
            # For now, we'll just return success
            # In the future, this could save to user preferences or settings
            return (
                True,
                "Preferences updated successfully!",
                {"preferences_updated": True},
            )

        except Exception as e:
            return False, f"Error updating preferences: {str(e)}", None
    else:
        return False, "Invalid form data", None


def handle_advanced_security_save(request, user):
    """Handle advanced security settings (currently placeholder)."""
    return (
        True,
        "Advanced security settings updated successfully!",
        {"security_updated": True},
    )

# =============================================================================
# USER RELATIONSHIPS VIEWS
# =============================================================================

def update_recommendations_after_relationship_change(user_id, action_description):
    """
    Helper function to update recommendations after relationship changes.
    
    Args:
        user_id: ID of the user to update recommendations for
        action_description: Description of the action that triggered the update
    """
    try:
        from users.tasks import trigger_recommendation_update_after_relationship_change
        
        # Trigger background calculation for the user (top 30)
        task = trigger_recommendation_update_after_relationship_change.delay(user_id, action_description)
        
        print(f"🔄 Triggered recommendation update for user {user_id} after {action_description}")
        print(f"📋 Task ID: {task.id}")
        
        return True
    except Exception as e:
        print(f"❌ Error triggering recommendation update: {e}")
        return False

def update_recommendations_for_multiple_users(user_ids, action_description):
    """
    Helper function to update recommendations for multiple users.
    
    Args:
        user_ids: List of user IDs to update recommendations for
        action_description: Description of the action that triggered the update
    """
    try:
        from django.core.cache import cache
        from users.utilsFolder.recommendations import build_user_recommendations_for_user
        
        # Clear cache for all users
        for user_id in user_ids:
            cache_key = f"user_recommendations_{user_id}"
            cache.delete(cache_key)
            print(f"🗑️ Cleared cache for user {user_id}")
        
        # Rebuild recommendations for all users
        for user_id in user_ids:
            build_user_recommendations_for_user(user_id)
            print(f"🔄 Updated recommendations for user {user_id} after {action_description}")
    except Exception as e:
        print(f"⚠️ Failed to update recommendations for multiple users after {action_description}: {e}")

@require_POST
def toggle_follow_view(request):
    """AJAX view to toggle follow relationship"""
    if not request.user.is_authenticated:
        return JsonResponse({
            'success': False,
            'message': 'You must be logged in to perform this action'
        }, status=401)
    
    try:
        target_username = request.POST.get('username')
        if not target_username:
            return JsonResponse({
                'success': False,
                'message': 'Username is required'
            }, status=400)
        
        target_user = CustomUser.objects.get(username=target_username)
        
        # Check if target user is private
        if target_user.is_private and not request.user.is_following(target_user):
            # Check if there's already a follow request (any status)
            try:
                from users.models import FollowRequest
                follow_request = FollowRequest.objects.filter(
                    from_user=request.user,
                    to_user=target_user
                ).first()
                
                if follow_request:
                    if follow_request.status == 'pending':
                        # Cancel the follow request
                        follow_request.status = 'cancelled'
                        follow_request.save()
                        
                        return JsonResponse({
                            'success': True,
                            'is_following': False,
                            'follow_request_sent': False,
                            'message': 'Follow request cancelled',
                            'relationship_data': get_user_relationship_data(request.user, target_user)
                        })
                    elif follow_request.status == 'cancelled':
                        # Re-send the follow request
                        follow_request.status = 'pending'
                        follow_request.save()
                        
                        return JsonResponse({
                            'success': True,
                            'is_following': False,
                            'follow_request_sent': True,
                            'message': 'Follow request sent',
                            'relationship_data': get_user_relationship_data(request.user, target_user)
                        })
                    else:
                        # Request was accepted/rejected, can't toggle
                        return JsonResponse({
                            'success': False,
                            'message': 'Follow request already processed'
                        }, status=400)
                else:
                    # Send follow request instead of following directly
                    success, message = send_follow_request(request_user=request.user, target_user=target_user)
                    
                    if success:
                        return JsonResponse({
                            'success': True,
                            'is_following': False,
                            'follow_request_sent': True,
                            'message': message,
                            'relationship_data': get_user_relationship_data(request.user, target_user)
                        })
                    else:
                        return JsonResponse({
                            'success': False,
                            'message': message
                        }, status=400)
            except ImportError:
                return JsonResponse({
                    'success': False,
                    'message': 'Follow request system not available'
                }, status=500)
        
        # Regular follow/unfollow for public accounts or already following
        success, is_following, message = toggle_follow(request.user, target_user)
        
        if success:
            # Get updated relationship data
            relationship_data = get_user_relationship_data(request.user, target_user)
            
            # Update recommendations for the current user
            update_recommendations_after_relationship_change(
                request.user.id, 
                f"follow action with {target_user.username}"
            )
            
            return JsonResponse({
                'success': True,
                'is_following': is_following,
                'follow_request_sent': False,
                'message': message,
                'relationship_data': relationship_data
            })
        else:
            return JsonResponse({
                'success': False,
                'message': message
            }, status=400)
            
    except CustomUser.DoesNotExist:
        return JsonResponse({
            'success': False,
            'message': 'User not found'
        }, status=404)
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': 'An error occurred'
        }, status=500)


@require_POST
def send_follow_request_view(request):
    """AJAX view to send follow request to private account"""
    if not request.user.is_authenticated:
        return JsonResponse({
            'success': False,
            'message': 'You must be logged in to perform this action'
        }, status=401)
    
    try:
        target_username = request.POST.get('username')
        message = request.POST.get('message', '')
        
        if not target_username:
            return JsonResponse({
                'success': False,
                'message': 'Username is required'
            }, status=400)
        
        target_user = CustomUser.objects.get(username=target_username)
        success, message = send_follow_request(request.user, target_user, message)
        
        if success:
            # Update recommendations for the current user
            update_recommendations_after_relationship_change(
                request.user.id, 
                f"follow request sent to {target_user.username}"
            )
            
            return JsonResponse({
                'success': True,
                'message': message,
                'relationship_data': get_user_relationship_data(request.user, target_user)
            })
        else:
            return JsonResponse({
                'success': False,
                'message': message
            }, status=400)
            
    except CustomUser.DoesNotExist:
        return JsonResponse({
            'success': False,
            'message': 'User not found'
        }, status=404)
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': 'An error occurred'
        }, status=500)


@require_POST
def handle_follow_request_response_view(request):
    """AJAX view to accept/reject follow requests"""
    if not request.user.is_authenticated:
        return JsonResponse({
            'success': False,
            'message': 'You must be logged in to perform this action'
        }, status=401)
    
    try:
        target_username = request.POST.get('username')
        action = request.POST.get('action')  # 'accept' or 'reject'
        
        if not target_username or action not in ['accept', 'reject']:
            return JsonResponse({
                'success': False,
                'message': 'Invalid parameters'
            }, status=400)
        
        target_user = CustomUser.objects.get(username=target_username)
        success, message = handle_follow_request_response(request.user, target_user, action)
        
        if success:
            # Update recommendations for both users when follow request is accepted
            if action == 'accept':
                update_recommendations_for_multiple_users(
                    [request.user.id, target_user.id], 
                    f"follow request acceptance between {request.user.username} and {target_user.username}"
                )
            
            return JsonResponse({
                'success': True,
                'message': message,
                'action': action
            })
        else:
            return JsonResponse({
                'success': False,
                'message': message
            }, status=400)
            
    except CustomUser.DoesNotExist:
        return JsonResponse({
            'success': False,
            'message': 'User not found'
        }, status=404)
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': 'An error occurred'
        }, status=500)


@require_POST
def toggle_close_friend_view(request):
    """AJAX view to toggle close friend relationship"""
    if not request.user.is_authenticated:
        return JsonResponse({
            'success': False,
            'message': 'You must be logged in to perform this action'
        }, status=401)
    
    try:
        target_username = request.POST.get('username')
        if not target_username:
            return JsonResponse({
                'success': False,
                'message': 'Username is required'
            }, status=400)
        
        target_user = CustomUser.objects.get(username=target_username)
        success, is_close_friend, message = toggle_close_friend(request.user, target_user)
        
        if success:
            # Get updated relationship data
            relationship_data = get_user_relationship_data(request.user, target_user)
            
            # Update recommendations for the current user
            update_recommendations_after_relationship_change(
                request.user.id, 
                f"close friend action with {target_user.username}"
            )
            
            return JsonResponse({
                'success': True,
                'is_close_friend': is_close_friend,
                'message': message,
                'relationship_data': relationship_data
            })
        else:
            return JsonResponse({
                'success': False,
                'message': message
            }, status=400)
            
    except CustomUser.DoesNotExist:
        return JsonResponse({
            'success': False,
            'message': 'User not found'
        }, status=404)
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': 'An error occurred'
        }, status=500)


def get_relationship_status_view(request):
    """AJAX view to get current relationship status"""
    if not request.user.is_authenticated:
        return JsonResponse({
            'success': False,
            'message': 'You must be logged in to perform this action'
        }, status=401)
    
    try:
        target_username = request.GET.get('username')
        if not target_username:
            return JsonResponse({
                'success': False,
                'message': 'Username is required'
            }, status=400)
        
        target_user = CustomUser.objects.get(username=target_username)
        relationship_data = get_user_relationship_data(request.user, target_user)
        
        return JsonResponse({
            'success': True,
            'relationship_data': relationship_data
        })
        
    except CustomUser.DoesNotExist:
        return JsonResponse({
            'success': False,
            'message': 'User not found'
        }, status=404)
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': 'An error occurred'
        }, status=500)


def get_follow_requests_view(request):
    """AJAX view to get pending follow requests for the current user"""
    if not request.user.is_authenticated:
        return JsonResponse({
            'success': False,
            'message': 'You must be logged in to perform this action'
        }, status=401)
    
    try:
        # Get pending follow requests for the current user
        from .models import FollowRequest
        pending_requests = FollowRequest.objects.filter(
            to_user=request.user,
            status='pending'
        ).select_related('from_user').order_by('-created_at')
        
        # Format the requests data
        requests_data = []
        for req in pending_requests:
            requests_data.append({
                'id': req.id,
                'from_user': {
                    'username': req.from_user.username,
                    'first_name': req.from_user.first_name,
                    'last_name': req.from_user.last_name,
                    'profile_picture_url': req.from_user.profile_picture.url if req.from_user.profile_picture else None,
                },
                'message': req.message,
                'created_at': req.created_at.isoformat(),
            })
        
        return JsonResponse({
            'success': True,
            'requests': requests_data
        })
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': 'An error occurred'
        }, status=500)


@require_POST
def refresh_user_recommendations_view(request):
    """AJAX view to refresh recommendations for the current user"""
    if not request.user.is_authenticated:
        return JsonResponse({
            'success': False,
            'message': 'You must be logged in to perform this action'
        }, status=401)
    
    try:
        from users.tasks import get_user_recommendations_for_display
        import time
        
        # Generate new rotation key and store in session for future page loads
        session_key = f'recommendations_rotation_{request.user.id}'
        new_rotation_key = int(time.time())
        request.session[session_key] = new_rotation_key
        request.session.save()
        
        result = get_user_recommendations_for_display(
            request.user.id, 
            limit=4, 
            rotation_key=new_rotation_key
        )
        
        # 'pending' = no recommendations yet, calculation queued: not an error
        if result.get('status') in ('success', 'pending'):
            recommendations = result.get('recommendations', [])

            # Render the recommendations HTML using the template
            from django.template.loader import render_to_string
            recommendations_html = render_to_string('partials/recommendations_list.html', {
                'recommendations': recommendations
            })
            
            return JsonResponse({
                'success': True,
                'message': f'Recommendations refreshed successfully',
                'recommendations_count': len(recommendations),
                'recommendations_html': recommendations_html
            })
        else:
            return JsonResponse({
                'success': False,
                'message': f'Failed to get recommendations: {result.get("message", "Unknown error")}'
            }, status=500)
            
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': f'Failed to refresh recommendations: {str(e)}'
        }, status=500)


@require_http_methods(["GET"])
def get_user_recommendations_ajax(request):
    """AJAX view to get current recommendations for the user"""
    if not request.user.is_authenticated:
        return JsonResponse({
            'success': False,
            'message': 'You must be logged in to perform this action'
        }, status=401)
    
    try:
        from users.tasks import get_user_recommendations_for_display
        
        # Use session-based rotation key to keep recommendations stable
        session_key = f'recommendations_rotation_{request.user.id}'
        if session_key not in request.session:
            import time
            request.session[session_key] = int(time.time())
        
        rotation_key = request.session[session_key]
        
        result = get_user_recommendations_for_display(
            request.user.id, 
            limit=4, 
            rotation_key=rotation_key
        )
        
        # 'pending' = no recommendations yet, calculation queued: not an error
        if result.get('status') in ('success', 'pending'):
            recommendations = result.get('recommendations', [])

            # Render the recommendations HTML using the template
            from django.template.loader import render_to_string
            recommendations_html = render_to_string('partials/recommendations_list.html', {
                'recommendations': recommendations
            })
            
            return JsonResponse({
                'success': True,
                'recommendations_html': recommendations_html,
                'count': len(recommendations)
            })
        else:
            return JsonResponse({
                'success': False,
                'message': f'Failed to get recommendations: {result.get("message", "Unknown error")}'
            }, status=500)
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': f'Failed to get recommendations: {str(e)}'
        }, status=500)


@require_http_methods(["GET"])
def get_followers_list_view(request):
    """Get followers list for a user"""
    try:
        username = request.GET.get('username')
        if not username:
            return JsonResponse({
                'success': False,
                'message': 'Username is required'
            }, status=400)
        
        try:
            user = CustomUser.objects.get(username=username)
        except CustomUser.DoesNotExist:
            return JsonResponse({
                'success': False,
                'message': 'User not found'
            }, status=404)
        
        # Get followers
        followers = user.get_followers()
        
        # Prepare followers data with follow status
        followers_data = []
        for follower in followers:
            is_following = request.user.is_following(follower) if request.user.is_authenticated else False
            followers_data.append({
                'user': follower,
                'is_following': is_following
            })
        
        # Render the followers list template
        html = render_to_string('users/partials/followers_list.html', {
            'followers_data': followers_data,
            'profile_user': user,
            'current_user': request.user
        })
        
        return JsonResponse({
            'success': True,
            'html': html,
            'count': followers.count()
        })
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': f'Failed to get followers: {str(e)}'
        }, status=500)


@require_http_methods(["GET"])
def get_following_list_view(request):
    """Get following list for a user"""
    try:
        username = request.GET.get('username')
        if not username:
            return JsonResponse({
                'success': False,
                'message': 'Username is required'
            }, status=400)
        
        try:
            user = CustomUser.objects.get(username=username)
        except CustomUser.DoesNotExist:
            return JsonResponse({
                'success': False,
                'message': 'User not found'
            }, status=404)
        
        # Get following
        following = user.get_following()
        
        # Prepare following data with follow status
        following_data = []
        for following_user in following:
            is_following = request.user.is_following(following_user) if request.user.is_authenticated else False
            following_data.append({
                'user': following_user,
                'is_following': is_following
            })
        
        # Render the following list template
        html = render_to_string('users/partials/following_list.html', {
            'following_data': following_data,
            'profile_user': user,
            'current_user': request.user
        })
        
        return JsonResponse({
            'success': True,
            'html': html,
            'count': following.count()
        })
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': f'Failed to get following: {str(e)}'
        }, status=500)


@require_http_methods(["GET"])
def get_profile_posts_ajax(request):
    """AJAX view to get user posts for profile tabs"""
    try:
        username = request.GET.get('username')
        page = int(request.GET.get('page', 1))
        
        if not username:
            return JsonResponse({
                'success': False,
                'message': 'Username is required'
            }, status=400)
        
        try:
            user = CustomUser.objects.get(username=username)
        except CustomUser.DoesNotExist:
            return JsonResponse({
                'success': False,
                'message': 'User not found'
            }, status=404)
        
        # Import here to avoid circular imports
        from posts.models import Post
        from django.core.paginator import Paginator
        
        # Get user posts
        posts = Post.objects.filter(author=user).order_by('-created_at')
        
        # Paginate posts
        paginator = Paginator(posts, 12)  # 12 posts per page
        try:
            posts_page = paginator.page(page)
        except:
            posts_page = paginator.page(1)
        
        # Determine which template to use based on context
        # Check if this is a public profile (user viewing someone else's profile)
        is_public_profile = request.user != user if request.user.is_authenticated else True
        
        template_name = 'users/partials/profile_posts_grid_public.html' if is_public_profile else 'users/partials/profile_posts_grid.html'
        
        # Render the posts grid template
        html = render_to_string(template_name, {
            'user_posts': posts_page,
            'profile_user': user,
            'can_edit': request.user == user if request.user.is_authenticated else False
        })
        
        return JsonResponse({
            'success': True,
            'html': html,
            'has_next': posts_page.has_next(),
            'current_page': page,
            'total_pages': paginator.num_pages
        })
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': f'Failed to get posts: {str(e)}'
        }, status=500)


@require_http_methods(["GET"])
def get_notifications_ajax(request):
    """
    Get notifications for the current user with filtering and pagination.
    """
    if not request.user.is_authenticated:
        return JsonResponse({'success': False, 'message': 'Authentication required'}, status=401)
    
    try:
        # Get filter parameters
        notification_type = request.GET.get('type', 'all')
        page = int(request.GET.get('page', 1))
        per_page = 20
        
        # Import here to avoid circular imports
        from .models import Notification
        from .utils import sync_follow_request_notifications
        
        # Sync notifications before loading
        sync_follow_request_notifications()
        
        # Base queryset
        notifications = Notification.objects.filter(user=request.user).select_related('from_user').order_by('-created_at')
        
        # Filter by type - map category types to actual notification types
        if notification_type != 'all':
            if notification_type == 'follows':
                notifications = notifications.filter(notification_type__in=['follow_request', 'follow_request_accepted', 'follow_request_rejected', 'new_follower'])
            elif notification_type == 'likes':
                notifications = notifications.filter(notification_type='photo_liked')
            elif notification_type == 'comments':
                notifications = notifications.filter(notification_type='photo_commented')
            elif notification_type == 'system':
                notifications = notifications.filter(notification_type='system')
            else:
                # For any other specific notification type
                notifications = notifications.filter(notification_type=notification_type)
        
        # Pagination
        from django.core.paginator import Paginator
        paginator = Paginator(notifications, per_page)
        
        try:
            page_obj = paginator.page(page)
        except:
            page_obj = paginator.page(1)
        
        # Prepare notification data
        notifications_data = []
        for notification in page_obj:
            notification_data = {
                'id': notification.id,
                'type': notification.notification_type,
                'title': notification.title,
                'message': notification.message,
                'is_read': notification.is_read,
                'created_at': notification.created_at.isoformat(),
                'from_user': {
                    'username': notification.from_user.username,
                    'first_name': notification.from_user.first_name,
                    'last_name': notification.from_user.last_name,
                    'profile_picture': notification.from_user.profile_picture.url if notification.from_user.profile_picture else None,
                } if notification.from_user else None,
                'related_photo': {
                    'thumbnail_url': notification.related_photo.thumbnail.url if notification.related_photo and hasattr(notification.related_photo, 'thumbnail') else None,
                } if notification.related_photo else None,
                'related_collection': {
                    'name': notification.related_collection.name,
                    'cover_photo': {
                        'thumbnail_url': notification.related_collection.cover_photo.thumbnail.url if notification.related_collection.cover_photo and hasattr(notification.related_collection.cover_photo, 'thumbnail') else None,
                    } if notification.related_collection.cover_photo else None,
                } if notification.related_collection else None,
            }
            notifications_data.append(notification_data)
        
        # Get counts for each tab (only unread notifications)
        counts = {
            'all': Notification.objects.filter(user=request.user, is_read=False).count(),
            'follows': Notification.objects.filter(user=request.user, notification_type__in=['follow_request', 'follow_request_accepted', 'follow_request_rejected', 'new_follower'], is_read=False).count(),
            'likes': Notification.objects.filter(user=request.user, notification_type='photo_liked', is_read=False).count(),
            'comments': Notification.objects.filter(user=request.user, notification_type='photo_commented', is_read=False).count(),
            'system': Notification.objects.filter(user=request.user, notification_type='system', is_read=False).count(),
        }
        
        return JsonResponse({
            'success': True,
            'notifications': notifications_data,
            'counts': counts,
            'has_next': page_obj.has_next(),
            'has_previous': page_obj.has_previous(),
            'current_page': page_obj.number,
            'total_pages': paginator.num_pages,
        })
        
    except Exception as e:
        logger.error(f"Error getting notifications: {str(e)}")
        return JsonResponse({'success': False, 'message': 'Error loading notifications'}, status=500)


@require_POST
def mark_notification_read_ajax(request):
    """
    Mark a notification as read.
    """
    if not request.user.is_authenticated:
        return JsonResponse({'success': False, 'message': 'Authentication required'}, status=401)
    
    try:
        notification_id = request.POST.get('notification_id')
        if not notification_id:
            return JsonResponse({'success': False, 'message': 'Notification ID required'}, status=400)
        
        from .models import Notification
        notification = Notification.objects.filter(id=notification_id, user=request.user).first()
        
        if not notification:
            return JsonResponse({'success': False, 'message': 'Notification not found'}, status=404)
        
        notification.is_read = True
        notification.save()
        
        return JsonResponse({'success': True, 'message': 'Notification marked as read'})
        
    except Exception as e:
        logger.error(f"Error marking notification as read: {str(e)}")
        return JsonResponse({'success': False, 'message': 'Error updating notification'}, status=500)


@require_POST
def delete_notification_ajax(request):
    """
    Delete a notification.
    """
    if not request.user.is_authenticated:
        return JsonResponse({'success': False, 'message': 'Authentication required'}, status=401)
    
    try:
        notification_id = request.POST.get('notification_id')
        if not notification_id:
            return JsonResponse({'success': False, 'message': 'Notification ID required'}, status=400)
        
        from .models import Notification
        notification = Notification.objects.filter(id=notification_id, user=request.user).first()
        
        if not notification:
            return JsonResponse({'success': False, 'message': 'Notification not found'}, status=404)
        
        notification.delete()
        
        return JsonResponse({'success': True, 'message': 'Notification deleted'})
        
    except Exception as e:
        logger.error(f"Error deleting notification: {str(e)}")
        return JsonResponse({'success': False, 'message': 'Error deleting notification'}, status=500)


@require_POST
def mark_all_notifications_read_ajax(request):
    """
    Mark all notifications as read.
    """
    if not request.user.is_authenticated:
        return JsonResponse({'success': False, 'message': 'Authentication required'}, status=401)
    
    try:
        from .models import Notification
        updated_count = Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
        
        return JsonResponse({
            'success': True, 
            'message': f'{updated_count} notifications marked as read',
            'updated_count': updated_count
        })
        
    except Exception as e:
        logger.error(f"Error marking all notifications as read: {str(e)}")
        return JsonResponse({'success': False, 'message': 'Error updating notifications'}, status=500)


@require_POST
def clear_all_notifications_ajax(request):
    """
    Delete all notifications for the user.
    """
    if not request.user.is_authenticated:
        return JsonResponse({'success': False, 'message': 'Authentication required'}, status=401)
    
    try:
        from .models import Notification
        deleted_count, _ = Notification.objects.filter(user=request.user).delete()
        
        return JsonResponse({
            'success': True, 
            'message': f'{deleted_count} notifications deleted',
            'deleted_count': deleted_count
        })
        
    except Exception as e:
        logger.error(f"Error clearing all notifications: {str(e)}")
        return JsonResponse({'success': False, 'message': 'Error deleting notifications'}, status=500)


@require_POST
def handle_notification_action_ajax(request):
    """
    Handle notification-specific actions (like follow request responses).
    """
    if not request.user.is_authenticated:
        return JsonResponse({'success': False, 'message': 'Authentication required'}, status=401)
    
    try:
        notification_id = request.POST.get('notification_id')
        action = request.POST.get('action')
        
        if not notification_id or not action:
            return JsonResponse({'success': False, 'message': 'Notification ID and action required'}, status=400)
        
        from .models import Notification
        notification = Notification.objects.filter(id=notification_id, user=request.user).first()
        
        if not notification:
            return JsonResponse({'success': False, 'message': 'Notification not found'}, status=404)
        
        # Handle different notification types
        if notification.notification_type == 'follow_request' and notification.from_user:
            if action in ['accept', 'reject']:
                # Use existing follow request handling
                from .utils import handle_follow_request_response
                success, message = handle_follow_request_response(
                    request.user, 
                    notification.from_user, 
                    action
                )
                
                if success:
                    # Mark notification as read
                    notification.is_read = True
                    notification.save()
                    
                    return JsonResponse({'success': True, 'message': message})
                else:
                    return JsonResponse({'success': False, 'message': message}, status=400)
        
        return JsonResponse({'success': False, 'message': 'Action not supported for this notification type'}, status=400)
        
    except Exception as e:
        logger.error(f"Error handling notification action: {str(e)}")
        return JsonResponse({'success': False, 'message': 'Error processing action'}, status=500)


@require_http_methods(["GET"])
def get_notification_count_ajax(request):
    """
    Get unread notification count for the navbar badge.
    """
    if not request.user.is_authenticated:
        return JsonResponse({'success': False, 'count': 0}, status=401)
    
    try:
        from .models import Notification
        from .utils import sync_follow_request_notifications
        
        # Sync notifications before getting count
        sync_follow_request_notifications()
        
        unread_count = Notification.objects.filter(user=request.user, is_read=False).count()
        
        return JsonResponse({'success': True, 'count': unread_count})
        
    except Exception as e:
        logger.error(f"Error getting notification count: {str(e)}")
        return JsonResponse({'success': False, 'count': 0}, status=500)


@require_http_methods(["GET"])
def get_profile_collections_ajax(request):
    """AJAX view to get user collections for profile tabs"""
    try:
        username = request.GET.get('username')
        page = int(request.GET.get('page', 1))
        
        if not username:
            return JsonResponse({
                'success': False,
                'message': 'Username is required'
            }, status=400)
        
        try:
            user = CustomUser.objects.get(username=username)
        except CustomUser.DoesNotExist:
            return JsonResponse({
                'success': False,
                'message': 'User not found'
            }, status=404)
        
        # Import here to avoid circular imports
        from photos.models import Collection
        from django.core.paginator import Paginator
        
        # Get user collections with prefetched photos
        collections = Collection.objects.filter(owner=user).prefetch_related('photos').order_by('-created_at')
        
        # Debug: Log collections count
        print(f"DEBUG: Found {collections.count()} collections for user {username}")
        
        # Paginate collections
        paginator = Paginator(collections, 12)  # 12 collections per page
        try:
            collections_page = paginator.page(page)
        except:
            collections_page = paginator.page(1)
        
        # Determine which template to use based on context
        # Check if this is a public profile (user viewing someone else's profile)
        is_public_profile = request.user != user if request.user.is_authenticated else True
        
        template_name = 'users/partials/profile_collections_grid_public.html' if is_public_profile else 'users/partials/profile_collections_grid.html'
        
        # Render the collections grid template
        html = render_to_string(template_name, {
            'user_collections': collections_page,
            'profile_user': user,
            'can_edit': request.user == user if request.user.is_authenticated else False
        })
        
        return JsonResponse({
            'success': True,
            'html': html,
            'has_next': collections_page.has_next(),
            'current_page': page,
            'total_pages': paginator.num_pages
        })
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': f'Failed to get collections: {str(e)}'
        }, status=500)








# =============================================================================
# NEW PROFILE EDIT VIEWS
# =============================================================================

from django.contrib.auth import get_user_model
User = get_user_model()

def settings_view(request):
    return render(request, "users/settings/dashboard.html")


# -------Banner Edit --------
from users.forms import BannerForm
import os
@redirect_not_authenticated_user
def update_banner_view(request):
    if request.method == "POST":
        form = BannerForm(request.POST, request.FILES, instance=request.user)

        if form.is_valid():
            old_banner = User.objects.filter(pk=request.user.pk).values_list("banner_picture", flat=True).first()
            if old_banner:
                old_banner = os.path.join("media", old_banner)

            user = form.save()

            if old_banner and user.banner_picture and user.banner_picture.path != old_banner:
                if os.path.isfile(old_banner):
                    try:
                        os.remove(old_banner)
                        print(f"Ancienne bannière supprimée : {old_banner}")
                    except Exception as e:
                        print(f"Erreur suppression bannière : {e}")

            return redirect(f"/user/{request.user.username}/")

    else:
        form = BannerForm(instance=request.user)

    return render(request, "users/update_banner.html", {"form": form})

@redirect_not_authenticated_user
@require_POST  # destructive: never on GET
def delete_banner_view(request):
    user = request.user
    if user.banner_picture:
        # Supprimer le fichier du disque
        banner_path = user.banner_picture.path
        if os.path.isfile(banner_path):
            os.remove(banner_path)
        # Supprimer la référence dans la base
        user.banner_picture = None
        user.save()
    return redirect(f"/user/{request.user.username}/")