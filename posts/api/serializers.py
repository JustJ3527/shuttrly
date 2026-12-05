"""
Serializers for posts API
"""

from rest_framework import serializers
from posts.models import Post, PostLike, PostComment
from django.contrib.auth import get_user_model

User = get_user_model()


class PostAuthorSerializer(serializers.ModelSerializer):
    """Serializer for post author"""
    profile_picture = serializers.SerializerMethodField()
    
    class Meta:
        model = User
        fields = ['id', 'username', 'profile_picture']
    
    def get_profile_picture(self, obj):
        """Get profile picture URL"""
        if obj.profile_picture and obj.profile_picture.name != "profiles/default.jpg":
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.profile_picture.url)
        return None


class PostSerializer(serializers.ModelSerializer):
    """Serializer for Post model"""
    author = PostAuthorSerializer(read_only=True)
    cover_image_url = serializers.SerializerMethodField()
    
    class Meta:
        model = Post
        fields = [
            'id',
            'author',
            'title',
            'description',
            'tags',
            'post_type',
            'cover_image_url',
            'visibility',
            'is_featured',
            'likes_count',
            'comments_count',
            'views_count',
            'shares_count',
            'saves_count',
            'created_at',
            'updated_at',
            'published_at',
        ]
        read_only_fields = [
            'likes_count',
            'comments_count',
            'views_count',
            'shares_count',
            'saves_count',
        ]
    
    def get_cover_image_url(self, obj):
        """Get cover image URL for the post"""
        cover_url = obj.get_cover_image_url()
        if cover_url:
            request = self.context.get('request')
            if request:
                try:
                    return request.build_absolute_uri(cover_url)
                except Exception as e:
                    print(f"Error building absolute URI for post {obj.id}: {e}")
                    # Fallback to relative URL if absolute fails
                    return cover_url
        return None


class PostListSerializer(serializers.ModelSerializer):
    """Simplified serializer for post lists"""
    author = PostAuthorSerializer(read_only=True)
    cover_image_url = serializers.SerializerMethodField()
    
    class Meta:
        model = Post
        fields = [
            'id',
            'author',
            'title',
            'description',
            'tags',
            'post_type',
            'cover_image_url',
            'visibility',
            'is_featured',
            'likes_count',
            'comments_count',
            'views_count',
            'shares_count',
            'saves_count',
            'created_at',
            'updated_at',
            'published_at',
        ]
    
    def get_cover_image_url(self, obj):
        """Get cover image URL for the post"""
        cover_url = obj.get_cover_image_url()
        if cover_url:
            request = self.context.get('request')
            if request:
                try:
                    return request.build_absolute_uri(cover_url)
                except Exception as e:
                    print(f"Error building absolute URI for post {obj.id}: {e}")
                    # Fallback to relative URL if absolute fails
                    return cover_url
        return None

