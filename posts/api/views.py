"""
API views for posts
"""

from rest_framework import generics, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from rest_framework.pagination import PageNumberPagination
from rest_framework.authentication import SessionAuthentication
from rest_framework_simplejwt.authentication import JWTAuthentication
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404

from posts.models import Post
from .serializers import PostSerializer, PostListSerializer

User = get_user_model()


class StandardResultsSetPagination(PageNumberPagination):
    """Standard pagination for API responses"""
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100


class UserPostsAPIView(generics.ListAPIView):
    """API endpoint for listing posts by username"""
    serializer_class = PostListSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    authentication_classes = [JWTAuthentication, SessionAuthentication]
    pagination_class = StandardResultsSetPagination
    
    def get_queryset(self):
        """Get posts for the specified user"""
        username = self.kwargs.get('username')
        user = get_object_or_404(User, username=username)
        
        # Check if current user can see private posts
        if self.request.user.is_authenticated and self.request.user == user:
            # User viewing their own posts - show all
            queryset = Post.objects.filter(author=user)
        elif self.request.user.is_authenticated:
            # Check if following or if posts are public
            queryset = Post.objects.filter(
                author=user,
                visibility__in=['public', 'friends']
            )
        else:
            # Anonymous user - only public posts
            queryset = Post.objects.filter(
                author=user,
                visibility='public'
            )
        
        return queryset.select_related('author').prefetch_related('photos').order_by('-published_at', '-created_at')
    
    def get_serializer_context(self):
        """Add request to serializer context"""
        context = super().get_serializer_context()
        context['request'] = self.request
        return context


class PostListAPIView(generics.ListAPIView):
    """API endpoint for listing all posts (for authenticated users)"""
    serializer_class = PostListSerializer
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication, SessionAuthentication]
    pagination_class = StandardResultsSetPagination
    
    def get_queryset(self):
        """Get posts for the authenticated user"""
        user = self.request.user
        
        # Get posts from users the current user follows or public posts
        queryset = Post.objects.filter(
            visibility__in=['public', 'friends']
        ).select_related('author').prefetch_related('photos').order_by('-published_at', '-created_at')
        
        return queryset
    
    def get_serializer_context(self):
        """Add request to serializer context"""
        context = super().get_serializer_context()
        context['request'] = self.request
        return context


class PostDetailAPIView(generics.RetrieveAPIView):
    """API endpoint for retrieving a single post"""
    serializer_class = PostSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    authentication_classes = [JWTAuthentication, SessionAuthentication]
    queryset = Post.objects.all()
    
    def get_serializer_context(self):
        """Add request to serializer context"""
        context = super().get_serializer_context()
        context['request'] = self.request
        return context

