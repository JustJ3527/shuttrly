from django.shortcuts import render
from django.contrib.admin.views.decorators import staff_member_required
from django.conf import settings
from pathlib import Path
import json


@staff_member_required
def logs_json_view(request):
    logs_path = Path(settings.BASE_DIR) / "logs" / "user_logs.json"
    logs = []
    if logs_path.exists():
        with open(logs_path, "r", encoding="utf-8") as f:
            try:
                logs = json.load(f)
            except json.JSONDecodeError:
                logs = []

    return render(
        request,
        "logs/json_logs.html",
        {
            "logs": logs,
            "logs_data_json": json.dumps(logs),  # serialized for JS
        },
    )
