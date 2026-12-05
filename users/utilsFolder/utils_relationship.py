
# === Standard Library Imports ===
import logging
from typing import Tuple, Dict, Any

# === Third-Party Imports ===
from django.utils import timezone

# === Django Imports ===
from django.contrib.auth import get_user_model
from django.db import transaction

# === Local Imports ===
from users.models import UserRelationship, FollowRequest
from logs.utils import log_user_action_json

# Get the user model
User = get_user_model()

# Get the logger
logger = logging.getLogger(__name__)

# =============================================================================
# RELATIONSHIP UTILITIES
# =============================================================================
def toggle_follow(request_user: User, target_user: User) -> Tuple[bool, bool, str]:
    """
    Logic:
        - Public accounts: Direct follow/unfollow
        - Private accounts: Send follow request or cancel it
        - Already following: Unfollow directly
    
    Args:
        request_user: User making the follow request
        target_user: User to follow/unfollow
        
    Returns:
        tuple: (success: bool, is_following: bool, message: str)
    """
    try:
        # Validation
        if request_user == target_user:
            return False, False, "You cannot follow yourself"
        
        # Check if already following
        existing_follow = UserRelationship.objects.filter(
            from_user=request_user,
            to_user=target_user,
            relationship_type='follow'
        ).first()
        
        if existing_follow:
            # Unfollow logic
            return _handle_unfollow(request_user, target_user, existing_follow)
        else:
            # Follow logic
            return _handle_follow(request_user, target_user)

    except Exception as e:
        logger.error(f"Error toggling follow: {str(e)}")
        return False, False, "An error occurred while toggling follow"

def _handle_unfollow(request_user: User, target_user: User, existing_follow: UserRelationship) -> Tuple[bool, bool, str]:
    """
    Handle unfollow logic
    """
    try:
        with transaction.atomic():
            # Remove follow relationship
            existing_follow.delete()
            
            # Remove close friend relationship if it exists
            close_friend_rel = UserRelationship.objects.filter(
                from_user=request_user,
                to_user=target_user,
                relationship_type='close_friend'
            ).first()

            if close_friend_rel:
                close_friend_rel.delete()

            # Log action
            log_user_action_json(
                user=request_user,
                action='unfollow',
                extra_info={
                    'impacted_user_id': target_user.id,
                    'target_username': target_user.username,
                },
            )

            # Clean up follow request
            FollowRequest.objects.filter(
                from_user=request_user,
                to_user=target_user,
            ).delete()

            return True, False, f"Unfollowed {target_user.username}"

    except Exception as e:
        logger.error(f"Error handling unfollow: {str(e)}")
        return False, False, "An error occurred while handling unfollow"

def _handle_follow(request_user: User, target_user: User) -> Tuple[bool, bool, str]:
    """
    Handle follow logic
    """
    try:
        # Check if target user is private
        if target_user.is_private:
            return _handle_send_follow_request(request_user, target_user)
        else:
            return _handle_direct_follow(request_user, target_user)

    except Exception as e:
        logger.error(f"Error handling follow: {str(e)}")
        return False, False, "An error occurred while handling follow"

def _handle_send_follow_request(request_user: User, target_user: User) -> Tuple[bool, bool, str]:
    """
    Handle send follow request logic
    """
    try:
        # Check existing follow request
        existing_request = FollowRequest.objects.filter(
            from_user=request_user,
            to_user=target_user,
        ).first()

        if existing_request:
            return _handle_existing_follow_request(request_user, target_user, existing_request)
        else:
            # Create new follow request
            return _create_follow_request(request_user, target_user)

    except Exception as e:
        logger.error(f"Error handling send follow request: {str(e)}")
        return False, False, "An error occurred while handling send follow request"

def _handle_existing_follow_request(request_user: User, target_user: User, existing_request: FollowRequest) -> Tuple[bool, bool, str]:
    """Handle existing follow request logic for private accounts"""
    if existing_request.status == 'pending':
        # Cancel the request
        existing_request.status = 'cancelled'
        existing_request.save()

        return True, False, f"Follow request to {target_user.username} cancelled"

    elif existing_request.status == 'cancelled':
        # Re-send the request
        existing_request.status = 'pending'
        existing_request.save()

        # Notifications disabled: no follow request notification

        return True, False, f"Follow request to {target_user.username} sent"

    elif existing_request.status == 'rejected':
        # Update to pending (retry)
        existing_request.status = 'pending'
        existing_request.save()

        # Notifications disabled: no follow request notification

        return True, False, f"Follow request to {target_user.username} sent"

    else: # Accepted but should not happen
        return False, False, f"Follow request to {target_user.username} already accepted"

def _handle_direct_follow(request_user: User, target_user: User) -> Tuple[bool, bool, str]:
    """Handle direct follow logic for public accounts"""
    try:
        with transaction.atomic():
            # Create follow relationship
            relationship, created = UserRelationship.create_follow_relationship(request_user, target_user)

            if created:
                # Log action
                log_user_action_json(
                    user=request_user,
                    action='follow',
                    extra_info={
                        'impacted_user_id': target_user.id,
                        'target_username': target_user.username,
                    },
                )

                # Notifications disabled: no follow notification

                return True, True, f"Following {target_user.username}"
            else:
                return True, True, f"Already following {target_user.username}"

    except Exception as e:
        logger.error(f"Error handling direct follow: {str(e)}")
        return False, False, "An error occurred while handling direct follow"

def _create_follow_request(request_user: User, target_user: User, message: str = "") -> Tuple[bool, bool, str]:
    """Create a new follow request"""
    try:
        with transaction.atomic():
            # Create follow request
            follow_request = FollowRequest.objects.create(
                from_user=request_user,
                to_user=target_user,
                message=message
            )

            # Log action
            log_user_action_json(
                user=request_user,
                action='follow_request',
                extra_info={
                    'impacted_user_id': target_user.id,
                    'target_username': target_user.username,
                },
            )

            # Notifications disabled: no follow request notification

            return True, False, f"Follow request to {target_user.username} sent"

    except Exception as e:
        logger.error(f"Error creating follow request: {str(e)}")
        return False, False, "An error occurred while creating follow request"

# =============================================================================
# FOLLOW REQUEST MANAGEMENT
# =============================================================================
def send_follow_request(request_user: User, target_user: User, message: str = None) -> Tuple[bool, str]:
    """
    Send a follow request to a private account.
    
    Args:
        request_user: User sending the follow request
        target_user: User receiving the follow request
        message: Optional message with the request
        
    Returns:
        tuple: (success: bool, message: str)
    """
    try:
        # Validation
        if request_user == target_user:
            return False, "You cannot send a follow request to yourself"
        
        if not target_user.is_private:
            return False, "This user is public, you can follow directly"

        if request_user.is_following(target_user):
            return False, "You are already following this user"

        # Check existing follow request
        existing_request = FollowRequest.objects.filter(
            from_user=request_user,
            to_user=target_user,
        ).first()

        if existing_request and existing_request.status == 'pending':
            return False, "You already have a pending follow request for this user"

        # Create or update follow request
        if existing_request:
            existing_request.status = 'pending'
            existing_request.message = message
            existing_request.save()

        else:
            existing_request = FollowRequest.objects.create(
                from_user=request_user,
                to_user=target_user,
                message=message
            )

        return True, f"Follow request sent to {target_user.username}"

    except Exception as e:
        logger.error(f"Error sending follow request: {str(e)}")
        return False, "An error occurred while sending follow request"

def handle_follow_request_response(request_user: User, target_user: User, action: str) -> Tuple[bool, str]:
    """
    Handle follow request response (accept/reject).
    
    Args:
        request_user: User responding to the request (owner of private account)
        target_user: User whose request is being responded to
        action: 'accept' or 'reject'
        
    Returns:
        tuple: (success: bool, message: str)
    """
    try:
        # Validation
        if request_user == target_user:
            return False, "Invalid action"

        if not target_user.is_private:
            return False, "This user is public, you cannot respond to their follow request"

        if action not in ['accept', 'reject']:
            return False, "Invalid action"

        # Check existing follow request
        existing_request = FollowRequest.objects.filter(
            from_user=target_user,
            to_user=request_user,
            status='pending'
        ).first()

        if not existing_request:
            return False, "Follow request not found"

        # Process response
        if action == 'accept':
            return _accept_follow_request(existing_request, request_user, target_user)
        else:
            return _reject_follow_request(existing_request, request_user, target_user)
        
    except Exception as e:
        logger.error(f"Error handling follow request response: {str(e)}")
        return False, "An error occurred while handling follow request response"

def _accept_follow_request(follow_request: FollowRequest, request_user: User, target_user: User) -> Tuple[bool, str]:
    """Accept a follow request"""
    try:
        with transaction.atomic():
            # Update follow request status
            if follow_request.accept():
                # Log action
                log_user_action_json(
                    user=request_user,
                    action='follow_request_accepted',
                    extra_info={
                        'impacted_user_id': target_user.id,
                        'target_username': target_user.username,
                    },
                )

                # Notifications disabled: no follow request notification update

                return True, "Follow request accepted"

            else:
                return False, "Follow request not accepted"

    except Exception as e:
        logger.error(f"Error accepting follow request: {str(e)}")
        return False, "An error occurred while accepting follow request"

def _reject_follow_request(follow_request: FollowRequest, request_user: User, target_user: User) -> Tuple[bool, str]:
    """Reject a follow request"""
    try:
        with transaction.atomic():
            # Update follow request status
            if follow_request.reject():
                # Log action
                log_user_action_json(
                    user=request_user,
                    action='follow_request_rejected',
                    extra_info={
                        'impacted_user_id': target_user.id,
                        'target_username': target_user.username,
                    },
                )

                # Notifications disabled: no follow request notification update

                return True, "Follow request rejected"

            else:
                return False, "Follow request not rejected"

    except Exception as e:
        logger.error(f"Error rejecting follow request: {str(e)}")
        return False, "An error occurred while rejecting follow request"

# =============================================================================
# CLOSE FRIEND MANAGEMENT
# =============================================================================
def toggle_close_friend(request_user: User, target_user: User) -> Tuple[bool, bool, str]:
    """
    Toggle close friend relationship.
    
    Args:
        request_user: User making the close friend request
        target_user: User to add/remove as close friend
        
    Returns:
        tuple: (success: bool, is_close_friend: bool, message: str)
    """
    try:
        # Validation
        if request_user == target_user:
            return False, False, "You cannot add yourself as a close friend"
        
        # Check if already following (required for close friend)
        if not request_user.is_following(target_user):
            return False, False, "You must follow this user before adding them as a close friend"
        
        # Check if already a close friend
        existing_close_friend = UserRelationship.objects.filter(
            from_user=request_user,
            to_user=target_user,
            relationship_type='close_friend'
        ).first()
        
        if existing_close_friend:
            # Remove close friend relationship
            existing_close_friend.delete()

            return True, False, f"Removed {target_user.username} from close friends"
        else:
            # Add close friend relationship
            UserRelationship.objects.create(
                from_user=request_user,
                to_user=target_user,
                relationship_type='close_friend'
            )

            return True, True, f"Added {target_user.username} to close friends"

    except Exception as e:
        logger.error(f"Error toggling close friend: {str(e)}")
        return False, False, "An error occurred while toggling close friend"

# =============================================================================
# RELATIONSHIP DATA AND STATISTICS
# =============================================================================
def get_user_relationship_data(request_user: User, target_user: User) -> Dict[str, Any]:
    """
    Get user relationship data.
    
    Args:
        request_user: User making the request
        target_user: User to get relationship data for
        
    Returns:
        dict: Relationship data
    """
    try:
        if not request_user.is_authenticated or request_user == target_user:
            return _get_anonymous_relationship_data(target_user)

        # Get relationship status via relationships table
        is_following = UserRelationship.objects.filter(
            from_user=request_user,
            to_user=target_user,
            relationship_type='follow',
        ).exists()
        is_followed_by = UserRelationship.objects.filter(
            from_user=target_user,
            to_user=request_user,
            relationship_type='follow',
        ).exists()
        is_close_friend = UserRelationship.objects.filter(
            from_user=request_user,
            to_user=target_user,
            relationship_type='close_friend',
        ).exists()
        follow_request_status = _get_follow_request_status(request_user, target_user)
        # Fallback visibility logic
        can_see_profile = (not target_user.is_private) or is_following or (request_user == target_user)

        # Get statistics
        stats = UserRelationship.get_relationship_stats(target_user)

        # Determine relationship status
        relationship_status = _determine_relationship_status(is_following, is_followed_by)

        return {
            "can_follow": True,
            "can_close_friend": is_following,  # Can only add close friends if following
            "is_following": is_following,
            "is_followed_by": is_followed_by,
            "is_close_friend": is_close_friend,
            "relationship_status": relationship_status,
            "follow_request_status": follow_request_status,
            "can_see_profile": can_see_profile,
            "followers_count": stats['followers_count'],
            "following_count": stats['following_count'],
            "friends_count": stats['mutual_followers_count'],
            "close_friends_count": stats['close_friends_count'],
            "follow_requests_count": FollowRequest.get_pending_requests_for_user(target_user).count() if target_user.is_private else 0,
        }

    except Exception as e:
        logger.error(f"Error getting user relationship data: {str(e)}")
        return _get_anonymous_relationship_data(target_user)

def _get_anonymous_relationship_data(target_user: User) -> Dict[str, Any]:
    """Get relationship data for anonymous users"""
    stats = UserRelationship.get_relationship_stats(target_user)
    return {
        "can_follow": False,
        "can_close_friend": False,
        "is_following": False,
        "is_followed_by": False,
        "is_close_friend": False,
        "relationship_status": "none",
        "follow_request_status": "none",
        "can_see_profile": not target_user.is_private,
        "followers_count": stats['followers_count'],
        "following_count": stats['following_count'],
        "friends_count": stats['mutual_followers_count'],
        "close_friends_count": stats['close_friends_count'],
    }

def _get_follow_request_status(request_user: User, target_user: User) -> str:
    """Get follow request status"""
    try:
        if not target_user.is_private:
            return "none"

        follow_request = FollowRequest.objects.filter(
            from_user=request_user,
            to_user=target_user,
        ).first()

        if follow_request:
            return follow_request.status
        else:
            return "none"

    except Exception as e:
        logger.error(f"Error getting follow request status: {str(e)}")
        return "none"
    
def _determine_relationship_status(is_following: bool, is_followed_by: bool) -> str:
    """Determine relationship status"""
    if is_following and is_followed_by:
        return "friends"
    elif is_following:
        return "following"
    elif is_followed_by:
        return "followed_by"
    else:
        return "none"

def get_user_social_stats(user: User) -> Dict[str, Any]:
    """
    Get social statistics for a user.
    
    Args:
        user: User to get stats for
        
    Returns:
        dict: Social statistics
    """
    try:
        stats = UserRelationship.get_relationship_stats(user)
        follow_requests_stats = FollowRequest.get_follow_request_stats(user)

        return {
            **stats,
            **follow_requests_stats,
            "followers": UserRelationship.get_followers_queryset(user),
            "following": UserRelationship.get_following_queryset(user),
            "close_friends": UserRelationship.get_close_friends_queryset(user),
        }

    except Exception as e:
        logger.error(f"Error getting user social stats: {str(e)}")
        return {
            "followers_count": 0,
            "following_count": 0,
            "friends_count": 0,
            "close_friends_count": 0,
            "follow_requests_count": 0,
        }