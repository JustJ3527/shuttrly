"""
Utility functions for the posts app
"""

import re
from typing import List
from django.db import models
from django.contrib.auth import get_user_model
from .models import Post, PostLike, PostSave, PostComment

User = get_user_model()


def visible_posts_q(user) -> models.Q:
    """
    Q filter of the posts `user` is allowed to see.

    - own posts: always
    - 'public' posts: if the author's account is public, or the viewer follows the author
    - 'friends' posts: if author and viewer follow each other (CustomUser.get_friends)
    - 'private' posts: author only
    Anonymous users only see public posts of public accounts.
    """
    public_q = models.Q(visibility="public", author__is_private=False)
    if user is None or not user.is_authenticated:
        return public_q
    following_ids = list(user.get_following().values_list("id", flat=True))
    friend_ids = list(user.get_friends().values_list("id", flat=True))
    return (
        models.Q(author=user)
        | public_q
        | models.Q(visibility="public", author_id__in=following_ids)
        | models.Q(visibility="friends", author_id__in=friend_ids)
    )


def can_view_post(user, post) -> bool:
    return Post.objects.filter(visible_posts_q(user), pk=post.pk).exists()


def get_posts_by_hashtag(hashtag: str, user=None) -> List[Post]:
    """
    Get all posts containing a specific hashtag
    
    Args:
        hashtag (str): Hashtag to search for (with or without #)
        user: Optional user to filter by visibility
        
    Returns:
        List[Post]: List of posts with the hashtag
    """
    if not hashtag.startswith('#'):
        hashtag = f"#{hashtag}"
    
    posts = Post.objects.filter(tags__icontains=hashtag)
    
    posts = posts.filter(visible_posts_q(user))
    
    return posts.order_by('-published_at')


def get_trending_hashtags(limit: int = 10) -> List[dict]:
    """
    Get trending hashtags based on usage in posts
    
    Args:
        limit (int): Maximum number of hashtags to return
        
    Returns:
        List[dict]: List of trending hashtags with counts
    """
    
    # Get all posts with tags
    posts_with_tags = Post.objects.exclude(tags='')
    
    # Extract hashtags and count them
    hashtag_counts = {}
    for post in posts_with_tags:
        hashtags = post.get_tags_list()
        for hashtag in hashtags:
            hashtag_counts[hashtag] = hashtag_counts.get(hashtag, 0) + 1
    
    # Sort by count and return top hashtags
    trending = sorted(hashtag_counts.items(), key=lambda x: x[1], reverse=True)
    
    return [
        {'hashtag': hashtag, 'count': count} 
        for hashtag, count in trending[:limit]
    ]


def validate_hashtag(hashtag: str) -> bool:
    """
    Validate if a hashtag is properly formatted: only letters and digits
    
    Args:
        hashtag (str): Hashtag to validate
        
    Returns:
        bool: True if valid, False otherwise
    """
    if not hashtag:
        return False
    
    # Remove # if present for validation
    clean_hashtag = hashtag.lstrip('#')
    
    # Check length
    if len(clean_hashtag) < 1 or len(clean_hashtag) > 50:
        return False
    
    # Check if contains only letters and digits
    if not re.match(r'^[a-zA-Z0-9]+$', clean_hashtag):
        return False
    
    return True


def suggest_hashtags(text: str, limit: int = 5) -> List[str]:
    """
    Suggest hashtags based on text content
    
    Args:
        text (str): Text to analyze
        limit (int): Maximum number of suggestions
        
    Returns:
        List[str]: List of suggested hashtags
    """
    # Simple keyword extraction (you could enhance this with NLP)
    words = re.findall(r'\b\w+\b', text.lower())
    
    # Filter out common words and short words
    common_words = {'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 'of', 'with', 'by'}
    keywords = [word for word in words if len(word) > 2 and word not in common_words]
    
    # Count word frequency
    word_counts = {}
    for word in keywords:
        word_counts[word] = word_counts.get(word, 0) + 1
    
    # Return top keywords as hashtags
    top_keywords = sorted(word_counts.items(), key=lambda x: x[1], reverse=True)
    
    return [f"#{word}" for word, _ in top_keywords[:limit]]


# === POST ENGAGEMENT UTILITIES ===

def toggle_post_like(user: User, post: Post) -> dict:
    """
    Toggle like status for a post
    
    Args:
        user: User performing the action
        post: Post to like/unlike
        
    Returns:
        dict: Result with status and updated counts
    """
    try:
        existing_like = PostLike.objects.get(user=user, post=post)
        existing_like.delete()
        post.likes_count = max(0, post.likes_count - 1)
        post.save(update_fields=['likes_count'])
        
        return {
            'liked': False,
            'likes_count': post.likes_count,
            'message': 'Post unliked'
        }
    except PostLike.DoesNotExist:
        PostLike.objects.create(user=user, post=post)
        post.likes_count += 1
        post.save(update_fields=['likes_count'])
        
        # Create notification for the post author (if not the same user)
        if user != post.author:
            from users.models import Notification
            Notification.create_notification(
                user=post.author,
                notification_type='photo_liked',
                title='Photo Liked',
                message=f'{user.username} liked your post',
                from_user=user,
                related_photo=post.content_object if hasattr(post.content_object, 'get_thumbnail_url') else None
            )
        
        return {
            'liked': True,
            'likes_count': post.likes_count,
            'message': 'Post liked'
        }


def toggle_post_save(user: User, post: Post) -> dict:
    """
    Toggle save status for a post
    
    Args:
        user: User performing the action
        post: Post to save/unsave
        
    Returns:
        dict: Result with status and updated counts
    """
    try:
        existing_save = PostSave.objects.get(user=user, post=post)
        existing_save.delete()
        post.saves_count = max(0, post.saves_count - 1)
        post.save(update_fields=['saves_count'])
        
        return {
            'saved': False,
            'saves_count': post.saves_count,
            'message': 'Post unsaved'
        }
    except PostSave.DoesNotExist:
        PostSave.objects.create(user=user, post=post)
        post.saves_count += 1
        post.save(update_fields=['saves_count'])
        
        return {
            'saved': True,
            'saves_count': post.saves_count,
            'message': 'Post saved'
        }


def delete_post_comment(user: User, comment: PostComment) -> dict:
    """
    Delete a comment from a post
    
    Args:
        user: User deleting the comment
        comment: Comment to delete
        
    Returns:
        dict: Result with status and updated counts
    """
    if comment.user != user:
        return {
            'success': False,
            'message': 'You can only delete your own comments'
        }
    
    post = comment.post
    comment.delete()
    
    # Update post comment count
    post.comments_count = max(0, post.comments_count - 1)
    post.save(update_fields=['comments_count'])
    
    return {
        'success': True,
        'message': 'Comment deleted',
        'comments_count': post.comments_count
    }


def get_user_feed_posts(user: User, page: int = 1, per_page: int = 20) -> dict:
    """
    Get personalized feed posts for a user
    
    Args:
        user: User to get feed for
        page: Page number for pagination
        per_page: Posts per page
        
    Returns:
        dict: Feed data with posts and pagination info
    """
    from django.core.paginator import Paginator
    
    # Get posts based on user's preferences and following
    # For now, get public posts and user's own posts
    posts = Post.objects.filter(
        visible_posts_q(user)
    ).select_related('author', 'content_type').prefetch_related('photos')
    
    # Order by engagement and recency
    posts = posts.annotate(
        engagement_score=models.F('likes_count') + models.F('comments_count') + models.F('views_count')
    ).order_by('-engagement_score', '-published_at')
    
    # Paginate results
    paginator = Paginator(posts, per_page)
    page_obj = paginator.get_page(page)
    
    return {
        'posts': page_obj,
        'has_next': page_obj.has_next(),
        'has_previous': page_obj.has_previous(),
        'total_pages': paginator.num_pages,
        'current_page': page
    }


def get_post_statistics(post: Post) -> dict:
    """
    Get comprehensive statistics for a post
    
    Args:
        post: Post to get statistics for
        
    Returns:
        dict: Post statistics
    """
    return {
        'likes_count': post.likes_count,
        'comments_count': post.comments_count,
        'views_count': post.views_count,
        'saves_count': post.saves_count,
        'shares_count': post.shares_count,
        'engagement_rate': calculate_engagement_rate(post),
        'created_at': post.created_at,
        'published_at': post.published_at
    }


def calculate_engagement_rate(post: Post) -> float:
    """
    Calculate engagement rate for a post
    
    Args:
        post: Post to calculate engagement for
        
    Returns:
        float: Engagement rate as percentage
    """
    total_engagement = post.likes_count + post.comments_count + post.saves_count
    if post.views_count > 0:
        return round((total_engagement / post.views_count) * 100, 2)
    return 0.0


def get_user_post_stats(user: User) -> dict:
    """
    Get post statistics for a user
    
    Args:
        user: User to get stats for
        
    Returns:
        dict: User post statistics
    """
    user_posts = Post.objects.filter(author=user)
    
    total_posts = user_posts.count()
    total_likes = sum(post.likes_count for post in user_posts)
    total_comments = sum(post.comments_count for post in user_posts)
    total_views = sum(post.views_count for post in user_posts)
    
    return {
        'total_posts': total_posts,
        'total_likes': total_likes,
        'total_comments': total_comments,
        'total_views': total_views,
        'average_engagement': round(total_likes / total_posts, 2) if total_posts > 0 else 0,
        'most_popular_post': user_posts.order_by('-likes_count').first()
    }