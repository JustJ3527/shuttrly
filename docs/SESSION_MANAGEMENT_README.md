# Session Management - No Automatic Expiration

## Overview

This document describes the implementation of session management that prevents automatic session expiration. Sessions now only expire when users manually log out.

## Changes Made

### 1. Django Backend (API)

#### Configuration JWT (`shuttrly/shuttrly/settings.py`)
- **Access Token Lifetime**: Changed from 1 hour to 365 days (effectively no expiration)
- **Refresh Token Lifetime**: Changed from 7 days to 365 days (effectively no expiration)
- **Token Rotation**: Disabled to prevent automatic token refresh
- **Blacklisting**: Disabled to prevent token invalidation

```python
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(days=365),  # 1 year - effectively no expiration
    'REFRESH_TOKEN_LIFETIME': timedelta(days=365),  # 1 year - effectively no expiration
    'ROTATE_REFRESH_TOKENS': False,  # Disable rotation to prevent automatic expiration
    'BLACKLIST_AFTER_ROTATION': False,  # Disable blacklisting
}
```

#### New API Endpoint (`shuttrly/users/api/views.py`)
- **Endpoint**: `POST /auth/refresh-session/`
- **Purpose**: Keep user sessions active and update online status
- **Authentication**: Required (IsAuthenticated)
- **Response**: Session refresh confirmation with timestamp

#### URL Configuration (`shuttrly/users/api/urls.py`)
- Added route for session refresh endpoint

### 2. iOS App

#### Constants (`ShuttrlyAppSwift/ShuttrlyApp/Core/Constants/AppConstants.swift`)
- Added new endpoint constant: `refreshSession = "/auth/refresh-session/"`

#### AuthService (`ShuttrlyAppSwift/ShuttrlyApp/Features/Authentication/Services/AuthService.swift`)
- **Session Refresh Timer**: Automatically refreshes session every 30 minutes
- **No Expiration Check**: Removed automatic token expiration validation
- **Manual Logout Only**: Sessions only expire when `logout()` is called
- **Automatic Refresh**: Background session maintenance to keep sessions active

#### NetworkManager (`ShuttrlyAppSwift/ShuttrlyApp/Core/Utils/NetworkManager.swift`)
- **Error Handling**: Special handling for session refresh endpoint (401 errors don't trigger logout)
- **Graceful Degradation**: Failed refresh attempts don't invalidate existing sessions

## How It Works

### Session Lifecycle

1. **Login**: User authenticates and receives long-lived tokens
2. **Automatic Refresh**: Timer refreshes session every 30 minutes
3. **Persistent Session**: Session remains valid indefinitely
4. **Manual Logout Only**: Session expires only when user explicitly logs out

### Token Management

- **Access Tokens**: Valid for 365 days (effectively no expiration)
- **Refresh Tokens**: Valid for 365 days (effectively no expiration)
- **Storage**: Tokens stored in UserDefaults
- **Clearing**: Tokens only cleared on manual logout

### Error Handling

- **401 Errors**: Don't automatically logout users (except for session refresh endpoint)
- **Network Failures**: Don't invalidate existing sessions
- **Graceful Degradation**: App continues working even if refresh fails

## Benefits

1. **Better User Experience**: No unexpected logouts
2. **Persistent Sessions**: Users stay logged in across app restarts
3. **Reduced Authentication**: Fewer login prompts
4. **Background Maintenance**: Automatic session refresh without user intervention

## Security Considerations

1. **Manual Logout Required**: Users must explicitly log out to end sessions
2. **Long-lived Tokens**: Tokens remain valid for extended periods
3. **Device Security**: Users should secure their devices appropriately
4. **Session Monitoring**: Backend logs all session activities

## Testing

A comprehensive test suite has been created (`AuthServiceTests.swift`) that verifies:
- Sessions don't expire automatically
- Sessions only expire on manual logout
- Session refresh timer functionality
- Token storage and clearing behavior

## Usage

### For Users
- **Login Once**: Authenticate once and stay logged in
- **Manual Logout**: Use logout button to end session
- **No Timeouts**: Sessions won't expire due to inactivity

### For Developers
- **No Expiration Logic**: Remove any automatic session expiration code
- **Manual Logout Only**: Implement logout functionality in UI
- **Session Refresh**: Backend automatically maintains sessions

## Future Enhancements

1. **Session Analytics**: Track session duration and user behavior
2. **Device Management**: Allow users to view and manage active sessions
3. **Security Notifications**: Alert users about suspicious session activity
4. **Conditional Expiration**: Add optional session expiration for security-sensitive operations

## Migration Notes

- **Existing Users**: Will need to log in again after deployment
- **Token Rotation**: Disabled - existing refresh logic may need updates
- **Error Handling**: 401 errors no longer trigger automatic logout
- **Testing**: Verify logout functionality works correctly in all scenarios
