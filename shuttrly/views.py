from django.shortcuts import render
import logging

logger = logging.getLogger(__name__)

def home_view(request):
    context = {}
    
    if request.headers.get('Hx-Request'):
        return render(request, 'partials/home_partial.html', context)
    return render(request, 'home.html', context)