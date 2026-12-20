from django.urls import path

from .views import (
    chat,
    conversation_status,
    end_conversation,
    feedback_status,
    save_lead,
    start_conversation,
    submit_feedback,
    update_conversation_activity,
    website_audit,
)

urlpatterns = [
    path("chat/", chat, name="chat"),
    path("save-lead/", save_lead, name="save_lead"),
    path("audit/", website_audit, name="audit"),
    path("conversation/activity/", update_conversation_activity, name="conversation_activity"),
    path("conversation/end/", end_conversation, name="conversation_end"),
    path("conversation/start/", start_conversation, name="conversation_start"),
    path("conversation/status/", conversation_status, name="conversation_status"),
    path("conversation/feedback/", submit_feedback, name="submit_feedback"),
    path("conversation/feedback-status/", feedback_status, name="feedback_status"),
]