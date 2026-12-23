

import ipaddress
import socket
from urllib.parse import urlsplit
from django.views.decorators.clickjacking import xframe_options_exempt
from django.shortcuts import render
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import ensure_csrf_cookie
import json
import re
import requests
import tempfile
import os
import textwrap
import phonenumbers
from uuid import UUID

from datetime import datetime
from bs4 import BeautifulSoup
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.template.loader import get_template
from django.utils import timezone

from .models import Conversation, ConversationFeedback, Lead

from .knowledge_base import KNOWLEDGE_BASE, TEAM_CONTACT_RESPONSE
from .rag_knowledge_base import search_faqs

def is_safe_website_url(url):
    try:
        parsed = urlsplit(url)

        # Allow only HTTP and HTTPS
        if parsed.scheme not in ("http", "https"):
            return False

        # Reject missing hostnames and embedded credentials
        if not parsed.hostname or parsed.username or parsed.password:
            return False

        # Allow only standard web ports
        if parsed.port not in (None, 80, 443):
            return False

        hostname = parsed.hostname

        # Resolve hostname to IP addresses
        addresses = socket.getaddrinfo(
            hostname,
            None,
            type=socket.SOCK_STREAM
        )

        if not addresses:
            return False

        # Reject private, local and non-public IP addresses
        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])

            if not ip.is_global:
                return False

        return True

    except (ValueError, OSError, socket.gaierror):
        return False
TEAM_CONTACT_PATTERN = re.compile(
    r"\b(?:talk|speak|connect|contact|reach)\b.{0,40}"
    r"\b(?:team|someone|somebody|person|human|staff|representative|"
    r"promotionz(?:\.ai)?|us|you)\b|"
    r"\b(?:team|someone|somebody|person|human|staff|representative)\b"
    r".{0,40}\b(?:talk|speak|connect|contact|reach)\b",
    re.IGNORECASE,
)

SMALL_TALK_RESPONSES = {
    "hi": "Hello! 👋 Welcome to Promotionz.AI. How can I help you today?",
    "hello": "Hello! 👋 Welcome to Promotionz.AI. How can I help you today?",
    "hey": "Hey! 👋 Welcome to Promotionz.AI. How can I help you today?",
    "hee": "Hey! 👋 Welcome to Promotionz.AI. How can I help you today?",
    "hii": "Hello! 👋 Welcome to Promotionz.AI. How can I help you today?",
    "hiii": "Hello! 👋 Welcome to Promotionz.AI. How can I help you today?",
    "heyy": "Hey! 👋 Welcome to Promotionz.AI. How can I help you today?",
    "hlo": "Hello! 👋 Welcome to Promotionz.AI. How can I help you today?",
    "helo": "Hello! 👋 Welcome to Promotionz.AI. How can I help you today?",
    "hallo": "Hello! 👋 Welcome to Promotionz.AI. How can I help you today?",
    "helloo": "Hello! 👋 Welcome to Promotionz.AI. How can I help you today?",
    "howdy": "Hey! 👋 Welcome to Promotionz.AI. How can I help you today?",
    "good morning": "Good morning! ☀️ How can I help you today?",
    "good afternoon": "Good afternoon! 😊 How can I help you today?",
    "good evening": "Good evening! 😊 How can I help you today?",
    "how are you": "I'm doing well, thanks for asking! 😊 I'm here to help with Promotionz.AI. How are you?",
    "how are you doing": "I'm doing well, thanks for asking! 😊 I'm here to help with Promotionz.AI. How are you?",
    "how are you today": "I'm doing well, thanks for asking! 😊 I'm here to help with Promotionz.AI. How are you?",
    "how are u": "I'm doing well, thanks for asking! 😊 I'm here to help with Promotionz.AI. How are you?",
    "how r you": "I'm doing well, thanks for asking! 😊 I'm here to help with Promotionz.AI. How are you?",
    "how r u": "I'm doing well, thanks for asking! 😊 I'm here to help with Promotionz.AI. How are you?",
    "hows it going": "I'm doing well, thanks for asking! 😊 How can I help you today?",
    "whats up": "Not much—I'm here and ready to help! 😊 What can I do for you?",
    "what about you": "I'm doing well, thanks for asking! 😊 How can I help you today?",
    "im fine": "Glad to hear it! 😊 What can I help you with today?",
    "im good": "Glad to hear it! 😊 What can I help you with today?",
    "who are you": "I'm the AI assistant of Promotionz.AI. I can help you understand our services, including website development, SEO/AEO, lead generation, paid ads, WhatsApp automation, branding, and AI solutions. How can I help you today?",
    "who are u": "I'm the AI assistant of Promotionz.AI. I can help you understand our services, including website development, SEO/AEO, lead generation, paid ads, WhatsApp automation, branding, and AI solutions. How can I help you today?",
    "what is your name": "I'm Promotionz.AI's virtual assistant. 😊 What can I help you with?",
    "are you a bot": "Yes, I'm Promotionz.AI's virtual assistant. I can help with questions about our services or connect you with our team.",
    "are you human": "I'm an AI assistant for Promotionz.AI. I can answer questions about our services or help you contact the team.",
    "thanks": "You're welcome! 😊 Is there anything else I can help you with?",
    "thank you": "You're welcome! 😊 Is there anything else I can help you with?",
    "thank u": "You're welcome! 😊 Is there anything else I can help you with?",
    "thank you so much": "You're very welcome! 😊 Is there anything else I can help you with?",
    "thx": "You're welcome! 😊 Is there anything else I can help you with?",
    "ty": "You're welcome! 😊 Is there anything else I can help you with?",
    "ok": "Sure! 😊 Let me know if you need anything else.",
    "okay": "Sure! 😊 Let me know if you need anything else.",
    "bye": "Goodbye! 👋 Feel free to reach out to Promotionz.AI anytime.",
    "goodbye": "Goodbye! 👋 Feel free to reach out to Promotionz.AI anytime.",
    "see you": "See you! 👋 Feel free to reach out if you need help with Promotionz.AI.",
    "sorry": "No worries! 😊 How can I help you?",
}


def normalize_text(text):
    if not text:
        return set()
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return {token for token in text.split() if token}


def normalize_small_talk_message(message):
    message = re.sub(r"['’]", "", message.lower())
    return " ".join(re.sub(r"[^a-z0-9\s]", " ", message).split())


def parse_json_body(request):
    if not request.body:
        return {}
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def is_valid_conversation_id(conversation_id):
    try:
        UUID(str(conversation_id))
    except (AttributeError, TypeError, ValueError):
        return False
    return True


def get_conversation_for_request(
    request,
    conversation_id=None,
    create_if_missing=False,
    set_session_conversation=True,
):
    conversation_id = conversation_id or request.session.get("conversation_id")
    if not conversation_id or not is_valid_conversation_id(conversation_id):
        if not create_if_missing:
            return None
        if not request.session.session_key:
            request.session.save()
        conversation = Conversation.objects.create(
            session_key=request.session.session_key
        )
        if set_session_conversation:
            request.session["conversation_id"] = str(conversation.id)
        return conversation

    try:
        conversation = Conversation.objects.get(id=conversation_id)
    except (Conversation.DoesNotExist, ValidationError, TypeError, ValueError):
        if not create_if_missing:
            return None
        if set_session_conversation:
            request.session.pop("conversation_id", None)
        if not request.session.session_key:
            request.session.save()
        conversation = Conversation.objects.create(
            session_key=request.session.session_key
        )
        if set_session_conversation:
            request.session["conversation_id"] = str(conversation.id)
        return conversation

    session_key = request.session.session_key
    if not session_key:
        if not create_if_missing:
            return None
        request.session.save()
        session_key = request.session.session_key

    if conversation.session_key is None:
        conversation.session_key = session_key
        conversation.save(update_fields=["session_key"])
    elif conversation.session_key != session_key:
        if create_if_missing:
            conversation = Conversation.objects.create(session_key=session_key)
            if set_session_conversation:
                request.session["conversation_id"] = str(conversation.id)
            return conversation
        return None

    if set_session_conversation:
        request.session["conversation_id"] = str(conversation.id)
    return conversation


def get_whatsapp_support_url():
    phone_number = getattr(settings, "WHATSAPP_PHONE_NUMBER", "").strip()
    message = getattr(settings, "WHATSAPP_MESSAGE", "Hello Promotionz.AI team, I would like assistance regarding my chatbot experience.").strip()

    if not phone_number:
        return None

    try:
        parsed = phonenumbers.parse(phone_number, None)
        if not phonenumbers.is_valid_number(parsed):
            return None
    except phonenumbers.NumberParseException:
        return None

    normalized_number = f"{parsed.country_code}{parsed.national_number}"
    encoded_message = requests.utils.quote(message)
    return f"https://wa.me/{normalized_number}?text={encoded_message}"


def get_feedback_result(conversation):
    feedback = getattr(conversation, "feedback", None)
    if feedback is None:
        return None, None

    if feedback.rating == ConversationFeedback.RATING_GOOD:
        return "Thank you for your valuable feedback!", None
    if feedback.rating == ConversationFeedback.RATING_AVERAGE:
        return (
            "Thank you for your feedback. We appreciate you sharing your experience.",
            TEAM_CONTACT_RESPONSE,
        )
    if feedback.rating == ConversationFeedback.RATING_POOR:
        return (
            "We're sorry your conversation didn't meet your expectations. Thank you for letting us know.",
            TEAM_CONTACT_RESPONSE,
        )
    return None, None


def find_best_match(message):
    if not message or not message.strip():
        return None

    message_words = normalize_text(message)
    message_lower = message.lower().strip()

    best_match = None
    highest_score = 0

    for item in KNOWLEDGE_BASE:
        score = 0
        question_lower = (item.get("question") or "").lower().strip()
        question_words = normalize_text(item.get("question") or "")

        if question_lower and (question_lower in message_lower or message_lower in question_lower):
            score += 35

        for keyword in item.get("keywords", []):
            keyword_lower = str(keyword).lower().strip()
            keyword_words = normalize_text(keyword)

            if not keyword_words:
                continue

            if keyword_lower in message_lower:
                score += max(12, len(keyword_words) * 18)
            else:
                common_words = message_words.intersection(keyword_words)
                if common_words:
                    score += len(common_words) * 7

        common_question_words = message_words.intersection(question_words)
        score += len(common_question_words) * 4

        if "cost" in message_lower and "website" in message_lower and "website" in question_lower and "cost" in question_lower:
            score += 20

        if "website" in message_lower and "video" in message_lower and "video" in question_lower and "website" in question_lower:
            score += 0

        if score > highest_score:
            highest_score = score
            best_match = item

    if highest_score < 5:
        return None

    return best_match


def chat(request):

    if request.method != "POST":
        return JsonResponse(
            {"error": "Only POST requests are allowed."},
            status=405
        )

    try:

        data = json.loads(request.body)

        conversation = get_conversation_for_request(request, create_if_missing=True)
        if conversation is None:
            return JsonResponse({"error": "Conversation not found."}, status=404)

        if conversation.status in {Conversation.STATUS_COMPLETED, Conversation.STATUS_FEEDBACK_SUBMITTED}:
            return JsonResponse(
                {
                    "error": "This conversation has already ended. Please refresh the page to start a new chat.",
                    "status": conversation.status,
                },
                status=409,
            )

        conversation.mark_activity()

        message = data.get("message", "").strip()
        print("TYPED MESSAGE RECEIVED:", message)

        if not message:
            return JsonResponse(
                {"error": "Message is required."},
                status=400
            )

        normalized_message = normalize_small_talk_message(message)
        small_talk_reply = SMALL_TALK_RESPONSES.get(normalized_message)
        if small_talk_reply:
            return JsonResponse({
                "reply": small_talk_reply,
                "options": [],
            })

        # ==========================================
        # FAQ MATCHING
        # ==========================================

        try:
            results = search_faqs(message, top_k=3)
            if results:
                best_match = results[0]
                if (
                    best_match.get("id") is not None
                    and best_match.get("final_score", 0) >= 0.38
                    ):
                    print("MATCHED FAQ:", best_match["question"])
                    print("SEMANTIC SCORE:", best_match["semantic_score"])
                    print("KEYWORD SCORE:", best_match["keyword_score"])
                    print("FINAL SCORE:", best_match["final_score"])

                    return JsonResponse({
                        "reply": best_match["answer"],
                        "options": []
                    })
        except Exception as exc:
            print("RAG FAQ search failed:", exc)

        if TEAM_CONTACT_PATTERN.search(message):
            return JsonResponse({
                "reply": TEAM_CONTACT_RESPONSE,
                "options": []
            })

        # ==========================================
        # FALLBACK RESPONSE
        # ==========================================

        return JsonResponse({
            "reply": (
                "Sorry, I can only help with questions related to "
                "Promotionz.AI and our services. Could you ask me about "
                "website development, SEO, lead generation, paid ads, "
                "automation, or AI solutions?"
            )
        })

    except json.JSONDecodeError:

        return JsonResponse(
            {"error": "Invalid JSON."},
            status=400
        )


@xframe_options_exempt
@ensure_csrf_cookie
def home(request):
    response = render(
        request,
        "index.html",
        {
            "whatsapp_support_url": get_whatsapp_support_url(),
            "team_contact_message": TEAM_CONTACT_RESPONSE,
        },
    )

    response["Content-Security-Policy"] = (
        "frame-ancestors 'self' "
        "https://promotionz.ai "
        "https://www.promotionz.ai"
    )

    return response

def update_conversation_activity(request):
    if request.method not in {"GET", "POST"}:
        return JsonResponse({"error": "Only GET and POST requests are allowed."}, status=405)

    payload = parse_json_body(request)
    if payload is None:
        return JsonResponse({"error": "Invalid JSON object."}, status=400)

    conversation_id = payload.get("conversation_id")
    if conversation_id and not is_valid_conversation_id(conversation_id):
        return JsonResponse({"error": "Invalid conversation ID."}, status=400)
    conversation = get_conversation_for_request(
        request,
        conversation_id,
        set_session_conversation=False,
    )

    if conversation is None:
        return JsonResponse({"error": "Conversation not found."}, status=404)

    if conversation.status in {Conversation.STATUS_COMPLETED, Conversation.STATUS_FEEDBACK_SUBMITTED}:
        return JsonResponse(
            {
                "success": True,
                "conversation_id": str(conversation.id),
                "status": conversation.status,
                "is_active": False,
            }
        )

    conversation.mark_activity()
    return JsonResponse(
        {
            "success": True,
            "conversation_id": str(conversation.id),
            "status": conversation.status,
            "last_activity": conversation.last_activity.isoformat(),
            "is_active": True,
        }
    )


def conversation_status(request):
    if request.method not in {"GET", "POST"}:
        return JsonResponse({"error": "Only GET and POST requests are allowed."}, status=405)

    payload = parse_json_body(request)
    if payload is None:
        return JsonResponse({"error": "Invalid JSON object."}, status=400)

    conversation_id = (
        payload.get("conversation_id")
        or request.GET.get("conversation_id")
        or request.session.get("conversation_id")
    )
    if not conversation_id:
        return JsonResponse({
            "conversation_id": None,
            "status": "not_started",
            "completed": False,
            "feedback_submitted": False,
            "has_feedback": False,
            "rating": None,
            "support_url": None,
        })

    explicit_id = payload.get("conversation_id") or request.GET.get("conversation_id")
    if explicit_id and not is_valid_conversation_id(explicit_id):
        return JsonResponse({"error": "Invalid conversation ID."}, status=400)

    conversation = get_conversation_for_request(request, conversation_id)

    if conversation is None:
        if not explicit_id:
            request.session.pop("conversation_id", None)
            return JsonResponse({
                "conversation_id": None,
                "status": "not_started",
                "completed": False,
                "feedback_submitted": False,
                "has_feedback": False,
                "rating": None,
                "support_url": None,
            })
        return JsonResponse({"error": "Conversation not found."}, status=404)

    feedback = getattr(conversation, "feedback", None)
    feedback_message, support_message = get_feedback_result(conversation)
    return JsonResponse(
        {
            "conversation_id": str(conversation.id),
            "status": conversation.status,
            "completed": conversation.status in {Conversation.STATUS_COMPLETED, Conversation.STATUS_FEEDBACK_SUBMITTED},
            "feedback_submitted": conversation.status == Conversation.STATUS_FEEDBACK_SUBMITTED,
            "has_feedback": feedback is not None,
            "rating": feedback.rating if feedback else None,
            "feedback_message": feedback_message,
            "support_message": support_message,
            "support_url": get_whatsapp_support_url() if feedback and feedback.rating in {
                ConversationFeedback.RATING_AVERAGE,
                ConversationFeedback.RATING_POOR,
            } else None,
        }
    )


def start_conversation(request):
    if request.method != "POST":
        return JsonResponse({"error": "Only POST requests are allowed."}, status=405)

    if not request.session.session_key:
        request.session.save()

    stored_id = request.session.get("conversation_id")
    conversation = get_conversation_for_request(request, stored_id) if stored_id else None

    if conversation and conversation.status == Conversation.STATUS_ACTIVE:
        return JsonResponse({
            "success": True,
            "conversation_id": str(conversation.id),
            "status": conversation.status,
        })

    request.session.pop("conversation_id", None)

    conversation = Conversation.objects.create(
        session_key=request.session.session_key
    )
    request.session["conversation_id"] = str(conversation.id)

    return JsonResponse({
        "success": True,
        "conversation_id": str(conversation.id),
        "status": conversation.status,
    })


def end_conversation(request):
    if request.method != "POST":
        return JsonResponse({"error": "Only POST requests are allowed."}, status=405)

    payload = parse_json_body(request)
    if payload is None:
        return JsonResponse({"error": "Invalid JSON object."}, status=400)

    conversation_id = payload.get("conversation_id")
    if not conversation_id:
        return JsonResponse({"error": "A conversation ID is required."}, status=400)
    if not is_valid_conversation_id(conversation_id):
        return JsonResponse({"error": "Invalid conversation ID."}, status=400)

    conversation = get_conversation_for_request(request, conversation_id)

    if conversation is None:
        return JsonResponse({"error": "Conversation not found."}, status=404)

    if conversation.status == Conversation.STATUS_FEEDBACK_SUBMITTED:
        return JsonResponse(
            {
                "success": True,
                "conversation_id": str(conversation.id),
                "status": conversation.status,
                "feedback_submitted": True,
                "feedback_required": False,
            }
        )

    if conversation.status == Conversation.STATUS_ACTIVE:
        conversation.complete()
        conversation.mark_activity()
    return JsonResponse(
        {
            "success": True,
            "conversation_id": str(conversation.id),
            "status": conversation.status,
            "feedback_required": conversation.status == Conversation.STATUS_COMPLETED,
        }
    )


def submit_feedback(request):
    if request.method != "POST":
        return JsonResponse({"error": "Only POST requests are allowed."}, status=405)

    payload = parse_json_body(request)
    if payload is None:
        return JsonResponse({"error": "Invalid JSON object."}, status=400)

    conversation_id = payload.get("conversation_id")
    if not conversation_id:
        return JsonResponse({"error": "A conversation ID is required."}, status=400)
    if not is_valid_conversation_id(conversation_id):
        return JsonResponse({"error": "Invalid conversation ID."}, status=400)

    rating = payload.get("rating")
    if not isinstance(rating, str):
        rating = ""
    rating = rating.strip().lower()
    comment = payload.get("comment", "")
    if not isinstance(comment, str):
        return JsonResponse({"error": "Comment must be text."}, status=400)
    comment = comment.strip()

    allowed_ratings = {
        ConversationFeedback.RATING_GOOD,
        ConversationFeedback.RATING_AVERAGE,
        ConversationFeedback.RATING_POOR,
    }
    if rating not in allowed_ratings:
        return JsonResponse({"error": "A valid rating is required."}, status=400)

    if len(comment) > 1000:
        return JsonResponse({"error": "Comment must be 1000 characters or fewer."}, status=400)

    try:
        with transaction.atomic():
            conversation = get_conversation_for_request(request, conversation_id)
            if conversation is None:
                return JsonResponse({"error": "Conversation not found."}, status=404)

            conversation = Conversation.objects.select_for_update().get(pk=conversation.pk)
            if conversation.status == Conversation.STATUS_FEEDBACK_SUBMITTED:
                return JsonResponse({"error": "Feedback has already been submitted for this conversation."}, status=409)
            if conversation.status != Conversation.STATUS_COMPLETED:
                return JsonResponse({"error": "End the conversation before submitting feedback."}, status=409)
            if ConversationFeedback.objects.filter(conversation=conversation).exists():
                return JsonResponse({"error": "Feedback has already been submitted for this conversation."}, status=409)

            feedback = ConversationFeedback.objects.create(
                conversation=conversation,
                rating=rating,
                comment=comment,
            )
    except (IntegrityError, ValidationError):
        return JsonResponse({"error": "Feedback has already been submitted for this conversation."}, status=409)

    if rating == ConversationFeedback.RATING_GOOD:
        message = "Thank you for your valuable feedback!"
    elif rating == ConversationFeedback.RATING_AVERAGE:
        message = "Thank you for your feedback. We appreciate you sharing your experience."
    else:
        message = "We're sorry your conversation didn't meet your expectations. Thank you for letting us know."

    response = {
        "success": True,
        "conversation_id": str(conversation.id),
        "status": conversation.status,
        "rating": feedback.rating,
        "message": message,
        "support_message": TEAM_CONTACT_RESPONSE if rating in {
            ConversationFeedback.RATING_AVERAGE,
            ConversationFeedback.RATING_POOR,
        } else None,
        "support_url": get_whatsapp_support_url() if rating in {
            ConversationFeedback.RATING_AVERAGE,
            ConversationFeedback.RATING_POOR,
        } else None,
    }
    return JsonResponse(response)


def feedback_status(request):
    if request.method not in {"GET", "POST"}:
        return JsonResponse({"error": "Only GET and POST requests are allowed."}, status=405)

    payload = parse_json_body(request)
    if payload is None:
        return JsonResponse({"error": "Invalid JSON object."}, status=400)

    conversation_id = payload.get("conversation_id") or request.GET.get("conversation_id")
    if not conversation_id:
        return JsonResponse({"error": "A conversation ID is required."}, status=400)
    if not is_valid_conversation_id(conversation_id):
        return JsonResponse({"error": "Invalid conversation ID."}, status=400)

    conversation = get_conversation_for_request(request, conversation_id)

    if conversation is None:
        return JsonResponse({"error": "Conversation not found."}, status=404)

    feedback = getattr(conversation, "feedback", None)
    return JsonResponse(
        {
            "conversation_id": str(conversation.id),
            "feedback_submitted": conversation.status == Conversation.STATUS_FEEDBACK_SUBMITTED,
            "has_feedback": feedback is not None,
            "rating": feedback.rating if feedback else None,
            "comment": feedback.comment if feedback else None,
        }
    )


def save_lead(request):

    if request.method != "POST":
        return JsonResponse(
            {"error": "Only POST requests are allowed."},
            status=405
        )

    try:

        data = json.loads(request.body)

        name = data.get("name", "").strip()
        phone = data.get("phone", "").strip()
        email = data.get("email", "").strip()
        website = data.get("website", "").strip()
        business_name = data.get("business_name", "").strip()
        industry = data.get("industry", "").strip()
        city = data.get("city", "").strip()
        requirement = data.get("requirement", "").strip()

        # Required fields
        if not name or not phone or not email:
            return JsonResponse(
                {
                    "error": "Name, phone and email are required."
                },
                status=400
            )

        # International phone number validation
        try:
            parsed_phone = phonenumbers.parse("+" + phone, None)

            if not phonenumbers.is_valid_number(parsed_phone):
                return JsonResponse(
                    {
                        "error": "Please enter a valid international phone number."
                    },
                    status=400
                )

        except phonenumbers.NumberParseException:
            return JsonResponse(
                {
                    "error": "Please enter a valid international phone number."
                },
                status=400
            )

        # Save lead into database
        lead = Lead.objects.create(
            name=name,
            phone=phone,
            email=email,
            website=website,
            business_name=business_name,
            industry=industry,
            city=city,
            requirement=requirement
        )

        return JsonResponse({
            "success": True,
            "message": "Lead saved successfully.",
            "lead_id": lead.id
        })

    except json.JSONDecodeError:

        return JsonResponse(
            {"error": "Invalid JSON."},
            status=400
        )
def website_audit(request):

    if request.method != "POST":
        return JsonResponse(
            {"error": "Only POST requests are allowed."},
            status=405
        )

    try:

        # Get website URL
        data = json.loads(request.body)

        website = data.get("website", "").strip()

        if not website:
            return JsonResponse(
                {"error": "Website URL is required."},
                status=400
            )

        # Add HTTPS if needed
        if not website.startswith(("http://", "https://")):
            website = "https://" + website

        if not is_safe_website_url(website):
            return JsonResponse(
             {"error": "Please enter a valid public website URL."},
              status=400
    )

        # ==================================================
        # DEFAULT VALUES
        # ==================================================

        phone_status = "Not Found"
        email_status = "Not Found"
        whatsapp_status = "Not Found"
        cta_status = "Not Found"

        title = "Not Found"
        description = "Not Found"

        h1_count = 0
        h2_count = 0
        images_count = 0
        missing_alt = 0

        https = (
            "Enabled"
            if website.startswith("https://")
            else "Not Enabled"
        )

        robots_status = "Not Found"
        sitemap_status = "Not Found"

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
            )
        }

        # ==================================================
        # FETCH WEBSITE
        # ==================================================

        try:
            response = requests.get(
            website,
            timeout=5,
            headers=headers,
            allow_redirects=False
         )
            if response.status_code != 200:

                return JsonResponse(
                    {
                        "error": (
                            f"Target website returned "
                            f"status code {response.status_code}."
                        )
                    },
                    status=400
                )

            soup = BeautifulSoup(
                response.text,
                "html.parser"
            )

        except requests.RequestException:

            return JsonResponse(
                {
                    "error": (
                        f"Could not reach or connect to {website}."
                    )
                },
                status=400
            )

        # ==================================================
        # PHONE
        # ==================================================

        page_text = soup.get_text()

        phone_pattern = r'(\+?\d[\d\s\-\(\)]{7,}\d)'

        phones = re.findall(
            phone_pattern,
            page_text
        )

        if phones:
            phone_status = "Found"

        # ==================================================
        # EMAIL
        # ==================================================

        email_pattern = (
            r'[A-Za-z0-9._%+-]+'
            r'@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'
        )

        emails = re.findall(
            email_pattern,
            response.text
        )

        if emails:
            email_status = "Found"

        # ==================================================
        # WHATSAPP
        # ==================================================

        if (
            "wa.me" in response.text.lower()
            or "whatsapp" in response.text.lower()
        ):
            whatsapp_status = "Found"

        # ==================================================
        # CTA
        # ==================================================

        cta_keywords = [
            "contact",
            "contact us",
            "get started",
            "book now",
            "request quote",
            "quote",
            "schedule demo",
            "demo",
            "buy now",
            "buy",
            "order now",
            "register",
            "sign up",
            "signup",
            "learn more",
            "download",
            "call now"
        ]

        elements = soup.find_all(
            ["a", "button", "input"]
        )

        for element in elements:

            if element.name == "input":

                text = element.get(
                    "value",
                    ""
                ).lower()

            else:

                text = element.get_text(
                    strip=True
                ).lower()

            if any(
                keyword in text
                for keyword in cta_keywords
            ):

                cta_status = "Found"
                break

        # ==================================================
        # TITLE
        # ==================================================

        if soup.title and soup.title.string:

            title = soup.title.string.strip()

        # ==================================================
        # META DESCRIPTION
        # ==================================================

        meta = soup.find(
            "meta",
            attrs={"name": "description"}
        )

        if meta and meta.get("content"):

            description = meta.get(
                "content"
            ).strip()

        # ==================================================
        # H1 / H2
        # ==================================================

        h1_tags = soup.find_all("h1")
        h2_tags = soup.find_all("h2")

        h1_count = len(h1_tags)
        h2_count = len(h2_tags)

        # ==================================================
        # IMAGES
        # ==================================================

        images = soup.find_all("img")

        images_count = len(images)

        for img in images:

            if not img.get("alt"):
                missing_alt += 1

        # ==================================================
        # ROBOTS.TXT
        # ==================================================

        try:

            robots_res = requests.get(
                website.rstrip("/") + "/robots.txt",
                timeout=3,
                headers=headers,
                allow_redirects=False
            )

            if robots_res.status_code == 200:
                robots_status = "Found"

        except requests.RequestException:

            pass

        # ==================================================
        # SITEMAP.XML
        # ==================================================

        try:

            sitemap_res = requests.get(
                website.rstrip("/") + "/sitemap.xml",
                timeout=3,
                headers=headers,
                allow_redirects=False
            )

            if sitemap_res.status_code == 200:
                sitemap_status = "Found"

        except requests.RequestException:

            pass

        # ==================================================
        # SCORE
        # ==================================================

        score = 0

        if title != "Not Found":
            score += 10

        if description != "Not Found":
            score += 8

        if h1_count >= 1:
            score += 8

        if h2_count >= 10:
            score += 7

        elif h2_count >= 5:
            score += 6

        elif h2_count >= 2:
            score += 4

        elif h2_count >= 1:
            score += 2

        # Image ALT
        if images_count == 0:

            score += 10

        else:

            alt_percentage = (
                (images_count - missing_alt)
                / images_count
            ) * 100

            if alt_percentage == 100:
                score += 10

            elif alt_percentage >= 95:
                score += 9

            elif alt_percentage >= 85:
                score += 8

            elif alt_percentage >= 70:
                score += 6

            elif alt_percentage >= 50:
                score += 4

            else:
                score += 2

        if https == "Enabled":
            score += 10

        if robots_status == "Found":
            score += 5

        if sitemap_status == "Found":
            score += 5

        if phone_status == "Found":
            score += 10

        if email_status == "Found":
            score += 10

        if whatsapp_status == "Found":
            score += 8

        if cta_status == "Found":
            score += 9

        score = min(score, 100)

        # ==================================================
        # GRADE
        # ==================================================

        if score >= 90:

            grade = "A+"
            remark = "Excellent Website"

        elif score >= 75:

            grade = "A"
            remark = "Very Good Website"

        elif score >= 60:

            grade = "B"
            remark = "Good Website"

        elif score >= 40:

            grade = "C"
            remark = "Fair Website"

        else:

            grade = "D"
            remark = "Poor Website"

        # ==================================================
        # RECOMMENDATIONS
        # ==================================================

        recommendations = []

        if title == "Not Found":

            recommendations.append(
                "Add a website title tag."
            )

        if description == "Not Found":

            recommendations.append(
                "Add a meta description to improve SEO."
            )

        if h1_count == 0:

            recommendations.append(
                "Add at least one H1 heading."
            )

        if h2_count == 0:

            recommendations.append(
                "Use H2 headings to organize your content."
            )

        if missing_alt > 0:

            recommendations.append(
                f"Add ALT text to {missing_alt} "
                "image(s) for better accessibility and SEO."
            )

        if https != "Enabled":

            recommendations.append(
                "Enable HTTPS to secure your website."
            )

        if robots_status == "Not Found":

            recommendations.append(
                "Create a robots.txt file."
            )

        if sitemap_status == "Not Found":

            recommendations.append(
                "Create a sitemap.xml file."
            )

        if phone_status == "Not Found":

            recommendations.append(
                "Add a contact phone number."
            )

        if email_status == "Not Found":

            recommendations.append(
                "Add a business email address."
            )

        if whatsapp_status == "Not Found":

            recommendations.append(
                "Add a WhatsApp contact button."
            )

        if cta_status == "Not Found":

            recommendations.append(
                "Add a Call-to-Action button."
            )

        if not recommendations:

            recommendations.append(
                "Great! Your website passed all basic audit checks."
            )

        # ==================================================
        # SAVE AUDIT RESULT FOR PDF
        # ==================================================

        context = {
            "website": website,
            "phone_status": phone_status,
            "score": score,
            "cta_status": cta_status,
            "email_status": email_status,
            "whatsapp_status": whatsapp_status,
            "grade": grade,
            "remark": remark,
            "title": title,
            "description": description,
            "h1_count": h1_count,
            "h2_count": h2_count,
            "images": images_count,
            "missing_alt": missing_alt,
            "https": https,
            "robots": robots_status,
            "sitemap": sitemap_status,
            "recommendations": recommendations,
            "audit_date": datetime.now().strftime(
                "%d %B %Y"
            )
        }

        request.session["last_audit_context"] = context

        # ==================================================
        # RETURN RESULT TO CHATBOT
        # ==================================================

        return JsonResponse({
            "success": True,
            **context
        })

    except json.JSONDecodeError:

        return JsonResponse(
            {"error": "Invalid JSON."},
            status=400
        )