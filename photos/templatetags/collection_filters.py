from django import template

register = template.Library()

@register.filter
def get_item(dictionary, key):
    """Get item from dictionary by key"""
    if dictionary and key in dictionary:
        return dictionary[key]
    return None


@register.filter
def has_tag(item, tag):
    """Check if item has a specific tag"""
    try:
        return item.has_tag(tag)
    except:
        return False

@register.filter
def get_tags_list(item):
    """Get tags list for an item"""
    try:
        return item.get_tags_list()
    except:
        return []


