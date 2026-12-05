"""
URL patterns for posts API
"""

from django.urls import path
from . import views

app_name = "posts_api"

urlpatterns = [
    # Posts endpoints
    path("posts/", views.PostListAPIView.as_view(), name="post-list"),
    path("posts/user/<str:username>/", views.UserPostsAPIView.as_view(), name="user-posts"),
    path("posts/<int:pk>/", views.PostDetailAPIView.as_view(), name="post-detail"),
]

