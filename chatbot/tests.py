import json
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from django.test import Client, TestCase, override_settings

from .knowledge_base import KNOWLEDGE_BASE
from .models import Conversation, ConversationFeedback
from .rag_knowledge_base import (
	FAQ_WORD_SETS,
	IDF,
	TOTAL_FAQS,
	_get_model_and_embeddings,
	calculate_keyword_phrase_bonus,
	calculate_keyword_score,
	document_frequency,
	rag_knowledge_base,
	search_faqs,
)
from .views import find_best_match, get_whatsapp_support_url


@override_settings(
	SECURE_SSL_REDIRECT=False,
	SESSION_COOKIE_SECURE=False,
	CSRF_COOKIE_SECURE=False,
)
class FAQMatchingTests(TestCase):
	def test_home_page_includes_controls_required_by_chat_script(self):
		response = self.client.get("/")

		self.assertEqual(response.status_code, 200)
		for element_id in (
			"chatBody",
			"userInput",
			"sendButton",
			"endChatButton",
			"feedbackPanel",
			"feedbackFormContent",
			"feedbackComment",
			"submitFeedbackBtn",
			"feedbackSupportMessage",
		):
			self.assertContains(response, f'id="{element_id}"')
		self.assertContains(response, "script.js?v=25")
		self.assertContains(response, 'id="endChatButton"')
		self.assertContains(response, 'id="endChatButton" type="button" class="secondary-btn" aria-label="End the current conversation" disabled hidden')
		self.assertContains(response, 'id="feedbackPanel" class="feedback-panel hidden"')
		self.assertContains(response, ">End Conversation</button>")
		self.assertNotContains(response, "Start Conversation")
		self.assertContains(response, 'data-team-contact-message="You can reach the Promotionz.AI team')
		self.assertContains(response, 'id="sendButton" aria-label="Send message" disabled')
		self.assertContains(response, 'class="quick-btn" disabled')
		self.assertContains(response, "How was your conversation with Promotionz.AI?")
		self.assertContains(response, "Please share any additional comments or suggestions.")
		self.assertContains(response, 'data-rating="good"')
		self.assertContains(response, 'data-rating="average"')
		self.assertContains(response, 'data-rating="poor"')
		self.assertNotContains(response, 'data-rating="excellent"')

	def test_feedback_is_not_automatically_triggered(self):
		script_path = Path(__file__).resolve().parent.parent / "static" / "script.js"
		script = script_path.read_text(encoding="utf-8")
		status_handler = script[
			script.index("async function fetchConversationStatus"):
			script.index("async function startConversation")
		]

		self.assertNotIn("INACTIVITY_TIMEOUT_MS", script)
		self.assertNotIn("resetInactivityTimer", script)
		self.assertNotIn("endConversation(true)", script)
		self.assertEqual(script.count("endConversation();"), 1)
		self.assertEqual(script.count("showFeedbackPanel();"), 1)
		self.assertIn("await startConversation(true);", status_handler)
		self.assertNotIn("showFeedbackPanel()", status_handler)

	def test_uploaded_faqs_are_added_once_with_unique_ids(self):
		faq_ids = [faq["id"] for faq in KNOWLEDGE_BASE]

		self.assertEqual(len(KNOWLEDGE_BASE), 288)
		self.assertEqual(len(faq_ids), len(set(faq_ids)))
		self.assertEqual(len(rag_knowledge_base), len(KNOWLEDGE_BASE))
		self.assertEqual(len(FAQ_WORD_SETS), len(KNOWLEDGE_BASE))
		self.assertEqual(TOTAL_FAQS, len(KNOWLEDGE_BASE))
		self.assertEqual(set(range(281, 289)), set(faq_ids[-8:]))
		self.assertEqual(
			"How can Promotionz.AI help my hospital?",
			next(faq["question"] for faq in KNOWLEDGE_BASE if faq["id"] == 230),
		)

		expected_document_frequency = Counter(
			word
			for word_set in FAQ_WORD_SETS
			for word in word_set
		)
		self.assertEqual(document_frequency, expected_document_frequency)
		self.assertEqual(set(IDF), set(expected_document_frequency))
		_, embeddings = _get_model_and_embeddings()
		self.assertEqual(len(embeddings), len(KNOWLEDGE_BASE))

	@patch("chatbot.rag_knowledge_base._get_model_and_embeddings")
	def test_exact_short_queries_select_their_intended_faqs(self, get_model_and_embeddings):
		expected_ids = {
			"who are you": 288,
			"who are u": 288,
			"who r u": 288,
			"who are ypu": 288,
			"who r you": 288,
			"who are yu": 288,
			"what is your role": 288,
			"google": 287,
			"local seo": 30,
			"website": 281,
			"web": 281,
			"web development": 281,
			"school": 282,
			"college": 282,
			"education": 282,
			"contact": 283,
			"team": 283,
			"support": 283,
			"phone": 284,
			"number": 284,
			"mobile": 284,
			"address": 285,
			"office": 285,
			"location": 286,
			"office location": 286,
			"websit": 281,
			"schoo": 282,
			"scholl": 282,
		}

		for query, expected_id in expected_ids.items():
			with self.subTest(query=query):
				result = search_faqs(query)
				self.assertEqual(result[0]["id"], expected_id)

		get_model_and_embeddings.assert_not_called()

	def test_identity_variations_return_the_same_faq_and_chat_answer(self):
		identity_answer = next(
			faq["answer"] for faq in KNOWLEDGE_BASE if faq["id"] == 288
		)
		queries = (
			"Who are you?",
			"Who are u?",
			"Who r u?",
			"Who are ypu?",
			"Who r you?",
			"Who are yu?",
		)

		for query in queries:
			with self.subTest(query=query):
				result = search_faqs(query)[0]
				self.assertEqual(result["id"], 288)
				self.assertEqual(result["answer"], identity_answer)

				response = self.client.post(
					"/api/chat/",
					data=json.dumps({"message": query}),
					content_type="application/json",
				)
				self.assertEqual(response.status_code, 200)
				self.assertEqual(response.json()["reply"], identity_answer)

	def test_google_ranking_and_google_visibility_return_distinct_answers(self):
		ranking_query = "How can I improve my Google ranking?"
		visibility_query = "How can my business appear on Google?"
		ranking_answer = (
			"Improving your website's SEO through relevant content, technical "
			"improvements, and local search optimisation can help improve its "
			"visibility in Google search results. Promotionz.AI provides SEO "
			"services to support this process. Specific rankings cannot be "
			"guaranteed."
		)
		visibility_answer = (
			"To improve your business's visibility on Google, maintain accurate "
			"business information online, create relevant website content, and "
			"improve your website's SEO. Promotionz.AI provides SEO and local "
			"search optimisation services to support online discovery."
		)

		for query, expected_id, expected_answer in (
			(ranking_query, 28, ranking_answer),
			(visibility_query, 287, visibility_answer),
		):
			with self.subTest(query=query):
				result = search_faqs(query)[0]
				self.assertEqual(result["id"], expected_id)
				self.assertEqual(result["answer"], expected_answer)

				response = self.client.post(
					"/api/chat/",
					data=json.dumps({"message": query}),
					content_type="application/json",
				)
				self.assertEqual(response.status_code, 200)
				self.assertEqual(response.json()["reply"], expected_answer)

	def test_existing_seo_and_audit_queries_still_match(self):
		self.assertEqual(search_faqs("SEO")[0]["id"], 26)
		self.assertEqual(search_faqs("audit")[0]["id"], 119)

	def test_requested_queries_return_the_intended_live_faq_answers(self):
		expected_ids = {
			"who are you": 288,
			"who are u": 288,
			"what is your role": 288,
			"what is promotionz.ai": 226,
			"what services do you provide": 225,
			"google": 287,
			"how can I improve my Google ranking": 28,
			"how can my business appear on Google": 287,
			"what is local SEO": 30,
			"explain local search optimisation": 30,
			"do you provide SEO services": 26,
			"what is AEO": 27,
			"what is the difference between SEO and AEO": 154,
			"do you work with hospitals and schools": 279,
			"do you provide digital marketing for hospitals": 279,
			"do you provide digital marketing for schools": 282,
			"do you provide website development": 281,
			"how do you generate leads": 249,
			"can you help my business get more customers": 249,
			"do you create landing pages": 249,
			"can I automate customer enquiries": 270,
			"do you offer WhatsApp integration": 56,
			"how does WhatsApp automation work": 56,
			"what are your AI solutions": 265,
			"can you explain your AI agents": 265,
			"how much do your services cost": 252,
			"do you provide a free website audit": 118,
			"can I get a consultation": 273,
			"how can I contact your team": 283,
			"what is your office location": 286,
			"do you guarantee Google rankings": 127,
		}
		faq_by_id = {faq["id"]: faq for faq in KNOWLEDGE_BASE}

		for question, expected_id in expected_ids.items():
			with self.subTest(question=question):
				expected_answer = faq_by_id[expected_id]["answer"]
				result = search_faqs(question)[0]
				self.assertEqual(result["id"], expected_id)
				self.assertEqual(result["answer"], expected_answer)

				response = self.client.post(
					"/api/chat/",
					data=json.dumps({"message": question}),
					content_type="application/json",
				)
				self.assertEqual(response.status_code, 200)
				self.assertEqual(response.json()["reply"], expected_answer)

	@patch("chatbot.views.search_faqs")
	def test_chat_uses_expected_greeting_without_faq_retrieval(self, search_faqs):
		response = self.client.post(
			"/api/chat/",
			data='{"message":"hi"}',
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(
			response.json()["reply"],
			"Hello! 👋 Welcome to Promotionz.AI. How can I help you today?",
		)
		search_faqs.assert_not_called()

	@patch("chatbot.rag_knowledge_base._get_model_and_embeddings")
	def test_exact_new_faq_questions_bypass_semantic_fallback(self, get_model_and_embeddings):
		new_faqs = [faq for faq in KNOWLEDGE_BASE if 281 <= faq["id"] <= 288]

		for faq in new_faqs:
			with self.subTest(faq_id=faq["id"]):
				result = search_faqs(faq["question"])

				self.assertEqual(result[0]["id"], faq["id"])
				self.assertEqual(result[0]["answer"], faq["answer"])
				self.assertEqual(result[0]["final_score"], 1.0)

		get_model_and_embeddings.assert_not_called()

	@patch("chatbot.rag_knowledge_base._get_model_and_embeddings")
	def test_unique_new_faq_keyword_phrase_bypasses_semantic_fallback(self, get_model_and_embeddings):
		result = search_faqs("What is the phone number?")

		self.assertEqual(result[0]["id"], 284)
		self.assertIn("latest verified phone number", result[0]["answer"])
		get_model_and_embeddings.assert_not_called()

	@patch("chatbot.rag_knowledge_base._get_model_and_embeddings")
	def test_chat_returns_new_faq_answer_instead_of_generic_fallback(self, get_model_and_embeddings):
		faq = next(faq for faq in KNOWLEDGE_BASE if faq["id"] == 281)
		response = self.client.post(
			"/api/chat/",
			data=json.dumps({"message": faq["question"]}),
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json()["reply"], faq["answer"])
		get_model_and_embeddings.assert_not_called()

	@patch("chatbot.rag_knowledge_base._get_model_and_embeddings")
	def test_chat_prefers_contact_faq_over_generic_contact_response(self, get_model_and_embeddings):
		faq = next(faq for faq in KNOWLEDGE_BASE if faq["id"] == 283)
		for message in ("contact", "I want to talk to the team"):
			with self.subTest(message=message):
				response = self.client.post(
					"/api/chat/",
					data=json.dumps({"message": message}),
					content_type="application/json",
				)

				self.assertEqual(response.status_code, 200)
				self.assertEqual(response.json()["reply"], faq["answer"])
				self.assertNotIn("contact@promotionz.ai", response.json()["reply"])

		get_model_and_embeddings.assert_not_called()

	def test_unrelated_question_keeps_safe_fallback(self):
		response = self.client.post(
			"/api/chat/",
			data='{"message":"Who won the World Cup?"}',
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 200)
		self.assertIn("I can only help with questions related to", response.json()["reply"])

	def test_ceo_cto_and_chair_person_queries_match_chairperson_faq(self):
		faq_index = next(
			index for index, faq in enumerate(rag_knowledge_base)
			if faq["id"] == 222
		)
		chairperson_answer = rag_knowledge_base[faq_index]["answer"]

		for question in (
			"Who is the CEO?",
			"Who is the CTO?",
			"Who is the chair person?",
		):
			with self.subTest(question=question):
				self.assertGreater(
					calculate_keyword_score(question, faq_index),
					0,
				)
				self.assertEqual(
					rag_knowledge_base[faq_index]["answer"],
					chairperson_answer,
				)

	@patch(
		"chatbot.views.search_faqs",
		return_value=[{
			"id": None,
			"question": "Fallback",
			"answer": "Fallback",
			"semantic_score": 0.1,
			"keyword_score": 0.0,
			"final_score": 0.1,
		}],
	)
	def test_chat_shows_team_contact_details_when_no_faq_matches(self, search_faqs):
		response = self.client.post(
			"/api/chat/",
			data='{"message":"Please connect me with a representative"}',
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 200)
		self.assertIn("contact@promotionz.ai", response.json()["reply"])
		self.assertIn("+91 90082 25122", response.json()["reply"])
		search_faqs.assert_called_once()

	@patch(
		"chatbot.views.search_faqs",
		return_value=[{
			"id": 1,
			"question": "What does Promotionz.AI do?",
			"answer": "RAG answer",
			"semantic_score": 0.9,
			"keyword_score": 1.0,
			"final_score": 0.9,
		}],
	)
	def test_chat_uses_rag_search(self, search_faqs):
		response = self.client.post(
			"/api/chat/",
			data='{"message":"what does promotionz.ai do?"}',
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json()["reply"], "RAG answer")
		self.assertEqual(response.json()["options"], [])
		search_faqs.assert_called_once_with(
			"what does promotionz.ai do?",
			top_k=3,
		)

	@patch(
		"chatbot.views.search_faqs",
		side_effect=RuntimeError("model unavailable"),
	)
	def test_chat_uses_fallback_when_rag_search_fails(self, search_faqs):
		response = self.client.post(
			"/api/chat/",
			data='{"message":"i need a website"}',
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 200)
		self.assertIn("I can only help with questions related to", response.json()["reply"])
		search_faqs.assert_called_once()

	@patch(
		"chatbot.views.search_faqs",
		return_value=[],
	)
	def test_chat_uses_out_of_scope_fallback_when_rag_has_no_results(self, search_faqs):
		response = self.client.post(
			"/api/chat/",
			data='{"message":"who won the world cup"}',
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 200)
		self.assertIn("I can only help with questions related to", response.json()["reply"])
		search_faqs.assert_called_once()

	@patch(
		"chatbot.views.search_faqs",
		return_value=[{
			"id": None,
			"question": "Fallback",
			"answer": "Our team can confirm the details for you.",
			"semantic_score": 0.12,
			"keyword_score": 0.0,
			"final_score": 0.12,
		}],
	)
	def test_chat_uses_scope_fallback_for_low_confidence_search(self, search_faqs):
		response = self.client.post(
			"/api/chat/",
			data='{"message":"weather"}',
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 200)
		self.assertIn("I can only help with questions related to", response.json()["reply"])
		self.assertNotIn("team can confirm", response.json()["reply"])
		search_faqs.assert_called_once()

	@patch("chatbot.views.search_faqs")
	def test_chat_answers_common_small_talk_without_faq_search(self, search_faqs):
		expected_replies = {
			"hi": "Hello!",
			"hee": "Hey!",
			"how are you": "I'm doing well, thanks for asking!",
			"how r u?": "I'm doing well, thanks for asking!",
			"what's up": "ready to help",
			"who are you": "I'm the AI assistant of Promotionz.AI.",
			"thank you so much": "You're very welcome!",
			"see you": "See you!",
		}

		for message, expected_reply in expected_replies.items():
			with self.subTest(message=message):
				response = self.client.post(
					"/api/chat/",
					data=json.dumps({"message": message}),
					content_type="application/json",
				)

				self.assertEqual(response.status_code, 200)
				self.assertIn(expected_reply, response.json()["reply"])

		search_faqs.assert_not_called()

	def test_exact_service_phrases_boost_the_relevant_faq(self):
		faq_by_id = {faq["id"]: faq for faq in rag_knowledge_base}
		for question, faq_id in (
			("Can you help my business appear higher on Google?", 28),
			("Can you manage Google Ads campaigns for my business?", 38),
			("Do you provide CRM setup services?", 66),
			("Can you make my website responsive for phones and tablets?", 15),
		):
			with self.subTest(question=question):
				self.assertEqual(
					1.0,
					calculate_keyword_phrase_bonus(question, faq_by_id[faq_id]),
				)

	def test_website_request_matches_website_development_faq(self):
		match = find_best_match("i need a website")

		self.assertIsNotNone(match)
		self.assertEqual(match["id"], 11)

	def test_website_pricing_question_matches_pricing_faq(self):
		match = find_best_match("how much does a website cost")

		self.assertIsNotNone(match)
		self.assertEqual(match["id"], 99)

	def test_video_content_question_does_not_match_pricing_faq(self):
		match = find_best_match("can you create video content")

		self.assertIsNotNone(match)
		self.assertEqual(match["id"], 98)

	@override_settings(WHATSAPP_PHONE_NUMBER="not-a-number")
	def test_whatsapp_number_validation_fails_for_invalid_numbers(self):
		self.assertIsNone(get_whatsapp_support_url())

	def test_feedback_rejects_invalid_rating(self):
		conversation = Conversation.objects.create(session_key=self.client.session.session_key)
		session = self.client.session
		session["conversation_id"] = str(conversation.id)
		session.save()

		response = self.client.post(
			"/api/conversation/feedback/",
			data=json.dumps({
				"conversation_id": str(conversation.id),
				"rating": "invalid",
				"comment": "Helpful chat",
			}),
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 400)
		self.assertIn("valid rating", response.json()["error"].lower())
		self.assertFalse(hasattr(conversation, "feedback"))

	def test_negative_feedback_returns_team_contact_details(self):
		conversation = Conversation.objects.create(session_key=self.client.session.session_key)
		session = self.client.session
		session["conversation_id"] = str(conversation.id)
		session.save()
		self.client.post(
			"/api/conversation/end/",
			data=json.dumps({"conversation_id": str(conversation.id)}),
			content_type="application/json",
		)

		response = self.client.post(
			"/api/conversation/feedback/",
			data=json.dumps({
				"conversation_id": str(conversation.id),
				"rating": "poor",
				"comment": "",
			}),
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 200)
		self.assertIn("contact@promotionz.ai", response.json()["support_message"])
		self.assertIn("+91 90082 25122", response.json()["support_message"])
		self.assertIn("sorry", response.json()["message"].lower())
		self.assertEqual(conversation.feedback.rating, "poor")

	def test_feedback_requires_an_ended_conversation(self):
		started = self.client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)
		conversation_id = started.json()["conversation_id"]

		response = self.client.post(
			"/api/conversation/feedback/",
			data=json.dumps({
				"conversation_id": conversation_id,
				"rating": "good",
				"comment": "",
			}),
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 409)
		self.assertEqual(ConversationFeedback.objects.count(), 0)

	def test_good_feedback_without_a_comment_is_saved_once(self):
		started = self.client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)
		conversation_id = started.json()["conversation_id"]
		self.client.post(
			"/api/conversation/end/",
			data=json.dumps({"conversation_id": conversation_id}),
			content_type="application/json",
		)

		response = self.client.post(
			"/api/conversation/feedback/",
			data=json.dumps({
				"conversation_id": conversation_id,
				"rating": "good",
			}),
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json()["message"], "Thank you for your valuable feedback!")
		feedback = ConversationFeedback.objects.get(conversation_id=conversation_id)
		self.assertEqual(feedback.rating, "good")
		self.assertEqual(feedback.comment, "")
		self.assertEqual(feedback.conversation.status, Conversation.STATUS_FEEDBACK_SUBMITTED)
		duplicate = self.client.post(
			"/api/conversation/feedback/",
			data=json.dumps({
				"conversation_id": conversation_id,
				"rating": "good",
			}),
			content_type="application/json",
		)
		self.assertEqual(duplicate.status_code, 409)
		self.assertEqual(ConversationFeedback.objects.filter(conversation_id=conversation_id).count(), 1)

	def test_average_feedback_returns_configured_whatsapp_contact(self):
		with override_settings(WHATSAPP_PHONE_NUMBER="+919008225122"):
			started = self.client.post(
				"/api/conversation/start/",
				data="{}",
				content_type="application/json",
			)
			conversation_id = started.json()["conversation_id"]
			self.client.post(
				"/api/conversation/end/",
				data=json.dumps({"conversation_id": conversation_id}),
				content_type="application/json",
			)
			response = self.client.post(
				"/api/conversation/feedback/",
				data=json.dumps({
					"conversation_id": conversation_id,
					"rating": "average",
					"comment": "Fine overall",
				}),
				content_type="application/json",
			)

		self.assertEqual(response.status_code, 200)
		self.assertIn("Thank you", response.json()["message"])
		self.assertIn("contact@promotionz.ai", response.json()["support_message"])
		self.assertTrue(response.json()["support_url"].startswith("https://wa.me/"))

	def test_feedback_status_restores_submitted_result_for_refresh(self):
		started = self.client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)
		conversation_id = started.json()["conversation_id"]
		self.client.post(
			"/api/conversation/end/",
			data=json.dumps({"conversation_id": conversation_id}),
			content_type="application/json",
		)
		submitted = self.client.post(
			"/api/conversation/feedback/",
			data=json.dumps({
				"conversation_id": conversation_id,
				"rating": "poor",
			}),
			content_type="application/json",
		)

		status = self.client.get("/api/conversation/status/")

		self.assertEqual(submitted.status_code, 200)
		self.assertEqual(status.json()["status"], Conversation.STATUS_FEEDBACK_SUBMITTED)
		self.assertEqual(status.json()["feedback_message"], submitted.json()["message"])
		self.assertEqual(status.json()["support_message"], submitted.json()["support_message"])

	def test_start_endpoint_is_idempotent_for_repeated_active_start(self):
		first = self.client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)
		second = self.client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)

		self.assertEqual(first.status_code, 200)
		self.assertEqual(second.status_code, 200)
		self.assertEqual(first.json()["conversation_id"], second.json()["conversation_id"])
		self.assertEqual(Conversation.objects.count(), 1)

	def test_start_after_feedback_preserves_old_feedback_and_creates_new_conversation(self):
		started = self.client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)
		old_id = started.json()["conversation_id"]
		self.client.post(
			"/api/conversation/end/",
			data=json.dumps({"conversation_id": old_id}),
			content_type="application/json",
		)
		self.client.post(
			"/api/conversation/feedback/",
			data=json.dumps({"conversation_id": old_id, "rating": "good"}),
			content_type="application/json",
		)

		new_chat = self.client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)
		new_id = new_chat.json()["conversation_id"]

		self.assertEqual(new_chat.status_code, 200)
		self.assertNotEqual(new_id, old_id)
		self.assertEqual(new_chat.json()["status"], Conversation.STATUS_ACTIVE)
		self.assertEqual(ConversationFeedback.objects.get(conversation_id=old_id).rating, "good")
		self.assertEqual(Conversation.objects.count(), 2)

	def test_old_activity_request_does_not_replace_new_session_conversation(self):
		old_chat = self.client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)
		old_id = old_chat.json()["conversation_id"]
		self.client.post(
			"/api/conversation/end/",
			data=json.dumps({"conversation_id": old_id}),
			content_type="application/json",
		)
		new_chat = self.client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)
		new_id = new_chat.json()["conversation_id"]

		activity = self.client.post(
			"/api/conversation/activity/",
			data=json.dumps({"conversation_id": old_id}),
			content_type="application/json",
		)

		self.assertEqual(activity.status_code, 200)
		self.assertEqual(activity.json()["status"], Conversation.STATUS_COMPLETED)
		self.assertEqual(self.client.session["conversation_id"], new_id)

	def test_start_with_csrf_cookie_creates_active_conversation(self):
		client = Client(enforce_csrf_checks=True)
		home = client.get("/")
		csrf_token = client.cookies["csrftoken"].value

		started = client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
			HTTP_X_CSRFTOKEN=csrf_token,
		)

		self.assertEqual(home.status_code, 200)
		self.assertEqual(started.status_code, 200)
		self.assertEqual(started.json()["status"], Conversation.STATUS_ACTIVE)

	def test_missing_and_malformed_conversation_ids_are_bad_requests(self):
		missing = self.client.post(
			"/api/conversation/end/",
			data="{}",
			content_type="application/json",
		)
		malformed = self.client.post(
			"/api/conversation/feedback/",
			data=json.dumps({
				"conversation_id": "not-a-uuid",
				"rating": "good",
			}),
			content_type="application/json",
		)

		self.assertEqual(missing.status_code, 400)
		self.assertEqual(malformed.status_code, 400)
		self.assertEqual(Conversation.objects.count(), 0)

	def test_conversation_cannot_be_ended_by_another_session(self):
		started = self.client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)
		other_client = self.client_class()
		response = other_client.post(
			"/api/conversation/end/",
			data=json.dumps({"conversation_id": started.json()["conversation_id"]}),
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 404)
		self.assertEqual(
			Conversation.objects.get(id=started.json()["conversation_id"]).status,
			Conversation.STATUS_ACTIVE,
		)

	def test_chat_recovers_when_session_references_another_sessions_conversation(self):
		other_client = self.client_class()
		other_started = other_client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)
		foreign_conversation_id = other_started.json()["conversation_id"]
		session = self.client.session
		session["conversation_id"] = foreign_conversation_id
		session.save()

		response = self.client.post(
			"/api/chat/",
			data=json.dumps({"message": "hello"}),
			content_type="application/json",
		)

		self.assertEqual(response.status_code, 200)
		self.assertIn("conversation_id", self.client.session)
		self.assertNotEqual(
			self.client.session["conversation_id"],
			foreign_conversation_id,
		)

	def test_conversation_starts_only_after_start_request_and_can_restart(self):
		status = self.client.get("/api/conversation/status/")
		self.assertEqual(status.status_code, 200)
		self.assertIsNone(status.json()["conversation_id"])
		self.assertEqual(status.json()["status"], "not_started")

		started = self.client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)
		self.assertEqual(started.status_code, 200)
		first_id = started.json()["conversation_id"]
		self.assertEqual(started.json()["status"], Conversation.STATUS_ACTIVE)

		ended = self.client.post(
			"/api/conversation/end/",
			data=json.dumps({"conversation_id": first_id}),
			content_type="application/json",
		)
		self.assertEqual(ended.status_code, 200)
		restarted = self.client.post(
			"/api/conversation/start/",
			data="{}",
			content_type="application/json",
		)
		self.assertEqual(restarted.status_code, 200)
		self.assertNotEqual(first_id, restarted.json()["conversation_id"])
		self.assertEqual(restarted.json()["status"], Conversation.STATUS_ACTIVE)
