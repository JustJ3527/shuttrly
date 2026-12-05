"""
API views for posts
"""

from rest_framework import generics
from rest_framework.permissions import IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.pagination import PageNumberPagination
from rest_framework.authentication import SessionAuthentication
from rest_framework_simplejwt.authentication import JWTAuthentication
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404

from posts.models import Post
from posts.utils import visible_posts_q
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
        
        queryset = Post.objects.filter(visible_posts_q(self.request.user), author=user)
        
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
        
        queryset = Post.objects.filter(
            visible_posts_q(user)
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

    def get_queryset(self):
        """Only posts the requester is allowed to see (404 otherwise)"""
        return Post.objects.filter(visible_posts_q(self.request.user))
    
    def get_serializer_context(self):
        """Add request to serializer context"""
        context = super().get_serializer_context()
        context['request'] = self.request
        return context

