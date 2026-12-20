
const chatBody = document.getElementById("chatBody");
const userInput = document.getElementById("userInput");
const sendButton = document.getElementById("sendButton");
const endChatButton = document.getElementById("endChatButton");
const feedbackPanel = document.getElementById("feedbackPanel");
const feedbackFormContent = document.getElementById("feedbackFormContent");
const feedbackComment = document.getElementById("feedbackComment");
const submitFeedbackBtn = document.getElementById("submitFeedbackBtn");
const feedbackSupportMessage = document.getElementById("feedbackSupportMessage");
const ratingButtons = document.querySelectorAll(".rating-btn");
const initialChatBodyMarkup = chatBody.innerHTML;

let leadData = {};
let leadStep = null;
let auditStep = null;
let auditUrl = "";
let conversationId = null;
let selectedFeedbackRating = "";
let feedbackSubmitInFlight = false;
let feedbackAlreadySubmitted = false;
let conversationStartRequest = null;
let startNewChatInFlight = false;
let endConversationInFlight = false;
let startNewChatButton = null;
let chatResponseQueue = Promise.resolve();
let conversationStarted = false;
let conversationGeneration = 0;

function getCsrfToken() {
    const match = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
}

function setConversationStarted(isStarted) {
    conversationStarted = isStarted;
    userInput.disabled = !isStarted;
    sendButton.disabled = !isStarted;
    document.querySelectorAll(".quick-btn").forEach(function(button) {
        button.disabled = !isStarted;
    });
    endChatButton.textContent = isStarted ? "End Conversation" : "Conversation Ended";
    endChatButton.hidden = !isStarted;
    endChatButton.setAttribute(
        "aria-label",
        isStarted ? "End the current conversation" : "Conversation ended"
    );
    endChatButton.disabled = !isStarted;

    if (isStarted) {
        userInput.focus();
    }
}

function setFeedbackSubmitting(isSubmitting) {
    feedbackSubmitInFlight = isSubmitting;
    submitFeedbackBtn.disabled = isSubmitting || feedbackAlreadySubmitted;
    submitFeedbackBtn.textContent = isSubmitting
        ? "Submitting..."
        : (feedbackAlreadySubmitted ? "Feedback Submitted" : "Submit Feedback");
    submitFeedbackBtn.setAttribute("aria-busy", String(isSubmitting));
    ratingButtons.forEach(function(button) {
        button.disabled = isSubmitting || feedbackAlreadySubmitted;
    });
    feedbackComment.disabled = isSubmitting || feedbackAlreadySubmitted;
}

async function updateConversationActivity() {
    if (!conversationId) {
        return;
    }
    const requestedConversationId = conversationId;
    const generation = conversationGeneration;

    try {
        const response = await fetch("/api/conversation/activity/", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": getCsrfToken()
            },
            body: JSON.stringify({ conversation_id: requestedConversationId })
        });

        const data = await response.json();
        if (
            generation !== conversationGeneration ||
            conversationId !== requestedConversationId
        ) {
            return;
        }
        if (response.ok && data.conversation_id) {
            conversationId = data.conversation_id;
            if (data.status === "completed" || data.status === "feedback_submitted") {
                setConversationStarted(false);
            }
        }
    } catch (error) {
        console.warn("Conversation activity update failed:", error);
    }
}

async function fetchConversationStatus() {
    const generation = conversationGeneration;
    try {
        const response = await fetch("/api/conversation/status/", {
            headers: {
                "X-CSRFToken": getCsrfToken()
            }
        });
        const data = await response.json();
        if (generation !== conversationGeneration) {
            return null;
        }

        if (response.status === 404) {
            await startConversation();
            return null;
        }

        if (!response.ok) {
            throw new Error(data.error || `Conversation status returned HTTP ${response.status}.`);
        }

        if (!data.conversation_id || data.status === "not_started") {
            await startConversation();
            return data;
        }

        conversationId = data.conversation_id;
        if (data.status === "active") {
            setConversationStarted(true);
        } else if (data.status === "completed") {
            await startConversation(true);
        } else if (data.feedback_submitted) {
            showFeedbackResult(data.feedback_message, data.support_message);
        } else {
            throw new Error("The conversation status response was incomplete.");
        }

        return data;
    } catch (error) {
        console.error("Conversation status lookup failed:", error);
        throw error;
    }
}

async function startConversation(resetChat = false) {
    if (conversationStartRequest) {
        return conversationStartRequest;
    }

    const request = (async function() {
        const response = await fetch("/api/conversation/start/", {
            method: "POST",
            credentials: "same-origin",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": getCsrfToken()
            },
            body: JSON.stringify({})
        });
        const data = await response.json();

        if (!response.ok || !data.conversation_id || data.status !== "active") {
            throw new Error(data.error || `Unable to start a conversation (HTTP ${response.status}).`);
        }

        conversationId = data.conversation_id;
        feedbackAlreadySubmitted = false;
        if (resetChat) {
            resetConversationUI();
        }
        hideFeedbackPanel();
        setConversationStarted(true);
        return data;
    })();

    conversationStartRequest = request;
    try {
        return await request;
    } finally {
        if (conversationStartRequest === request) {
            conversationStartRequest = null;
        }
    }
}

function resetConversationUI() {
    conversationGeneration += 1;
    leadData = {};
    leadStep = null;
    auditStep = null;
    auditUrl = "";
    chatResponseQueue = Promise.resolve();
    userInput.value = "";
    chatBody.innerHTML = initialChatBodyMarkup;
    bindQuickButtons();
}

function hideFeedbackPanel() {
    feedbackPanel.classList.add("hidden");
    feedbackFormContent.classList.remove("hidden");
    feedbackSupportMessage.classList.add("hidden");
    feedbackSupportMessage.replaceChildren();
    feedbackSupportMessage.classList.remove("error");
    feedbackComment.value = "";
    selectedFeedbackRating = "";
    ratingButtons.forEach(function(button) {
        button.classList.remove("selected");
        button.setAttribute("aria-pressed", "false");
    });
    setStartNewChatButtonState(false);
    setFeedbackSubmitting(false);
}

function showFeedbackPanel() {
    if (!feedbackPanel.classList.contains("hidden")) {
        return;
    }

    setConversationStarted(false);
    endChatButton.textContent = "Conversation Ended";
    endChatButton.disabled = true;
    feedbackPanel.classList.remove("hidden");
    feedbackSupportMessage.classList.add("hidden");
    feedbackSupportMessage.innerHTML = "";
    if (feedbackComment.value.trim()) {
        feedbackComment.focus();
    }
}

function showFeedbackSupportMessage(message, supportMessage) {
    feedbackSupportMessage.replaceChildren();
    const paragraph = document.createElement("p");
    paragraph.textContent = message;
    feedbackSupportMessage.appendChild(paragraph);

    if (supportMessage) {
        const contactParagraph = document.createElement("p");
        appendContactLinks(contactParagraph, supportMessage);
        feedbackSupportMessage.appendChild(contactParagraph);
    }

    if (supportMessage && window.whatsappSupportUrl) {
        const whatsappLink = document.createElement("a");
        whatsappLink.href = window.whatsappSupportUrl;
        whatsappLink.target = "_blank";
        whatsappLink.rel = "noopener noreferrer";
        whatsappLink.textContent = "Chat with us on WhatsApp";
        feedbackSupportMessage.appendChild(whatsappLink);
    }

    startNewChatButton = document.createElement("button");
    startNewChatButton.type = "button";
    startNewChatButton.className = "start-new-chat-btn";
    startNewChatButton.textContent = "Start New Chat";
    startNewChatButton.addEventListener("click", startNewChat);
    feedbackSupportMessage.appendChild(startNewChatButton);

    feedbackSupportMessage.classList.remove("hidden");
    feedbackSupportMessage.classList.remove("error");
}

function showFeedbackResult(message, supportMessage) {
    feedbackAlreadySubmitted = true;
    feedbackFormContent.classList.add("hidden");
    setConversationStarted(false);
    showFeedbackSupportMessage(message, supportMessage);
    feedbackPanel.classList.remove("hidden");
    setFeedbackSubmitting(false);
}

function showFeedbackError(message) {
    feedbackSupportMessage.replaceChildren();
    feedbackSupportMessage.textContent = message;
    feedbackSupportMessage.classList.add("error");
    feedbackSupportMessage.classList.remove("hidden");
}

function showConversationStartError(error) {
    console.error("Unable to initialize conversation:", error);
    addMessage(
        "Sorry, we couldn't start the chat. Please check your connection and try again.",
        "bot"
    );
    const retryButton = document.createElement("button");
    retryButton.type = "button";
    retryButton.className = "secondary-btn conversation-retry-btn";
    retryButton.textContent = "Retry";
    retryButton.addEventListener("click", function() {
        retryButton.disabled = true;
        fetchConversationStatus().then(function() {
            retryButton.remove();
        }).catch(function(retryError) {
            retryButton.disabled = false;
            showConversationStartError(retryError);
        });
    });
    chatBody.appendChild(retryButton);
    chatBody.scrollTop = chatBody.scrollHeight;
}

async function startNewChat() {
    if (startNewChatInFlight) {
        return;
    }

    startNewChatInFlight = true;
    setStartNewChatButtonState(true);
    try {
        await startConversation(true);
    } catch (error) {
        console.error("Unable to start a new conversation:", error);
        setStartNewChatButtonState(false);
        const errorMessage = document.createElement("p");
        errorMessage.className = "feedback-error-message";
        errorMessage.textContent = "We couldn't start a new chat. Please try again.";
        feedbackSupportMessage.appendChild(errorMessage);
    } finally {
        startNewChatInFlight = false;
    }
}

function setStartNewChatButtonState(isStarting) {
    [startNewChatButton].forEach(function(button) {
        if (!button) return;
        button.disabled = isStarting;
        button.textContent = isStarting ? "Starting..." : "Start New Chat";
    });
}

async function endConversation() {
    if (!conversationId || !conversationStarted || endConversationInFlight) {
        return;
    }

    const requestedConversationId = conversationId;
    const generation = conversationGeneration;

    const confirmed = window.confirm("Are you sure you want to end this conversation?");
    if (!confirmed) {
        return;
    }

    endConversationInFlight = true;
    try {
        const response = await fetch("/api/conversation/end/", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": getCsrfToken()
            },
            body: JSON.stringify({ conversation_id: requestedConversationId })
        });

        const data = await response.json();
        if (
            generation !== conversationGeneration ||
            conversationId !== requestedConversationId
        ) {
            return;
        }
        if (response.ok) {
            setConversationStarted(false);
            addMessage("Thanks for chatting with us. Please take a moment to share your feedback before you leave.", "bot");
            showFeedbackPanel();
            return;
        }

        if (data.error) {
            addMessage(data.error, "bot");
        }
    } catch (error) {
        console.error("Unable to end conversation:", error);
        addMessage("Sorry, we couldn't end the conversation. Please try again.", "bot");
    } finally {
        endConversationInFlight = false;
    }
}

async function submitFeedback() {
    if (feedbackSubmitInFlight || feedbackAlreadySubmitted) {
        return;
    }

    if (!selectedFeedbackRating || !conversationId) {
        showFeedbackError("Please choose a rating before submitting feedback.");
        return;
    }

    feedbackSupportMessage.classList.add("hidden");
    setFeedbackSubmitting(true);
    try {
        const response = await fetch("/api/conversation/feedback/", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": getCsrfToken()
            },
            body: JSON.stringify({
                conversation_id: conversationId,
                rating: selectedFeedbackRating,
                comment: feedbackComment.value.trim()
            })
        });

        const data = await response.json();
        if (!response.ok || data.error) {
            showFeedbackError(data.error || "Unable to submit feedback right now.");
            setFeedbackSubmitting(false);
            return;
        }

        feedbackAlreadySubmitted = true;
        showFeedbackResult(data.message, data.support_message);
    } catch (error) {
        console.error("Unable to submit feedback:", error);
        setFeedbackSubmitting(false);
        showFeedbackError("Sorry, we could not save your feedback. Please try again.");
    }
}

ratingButtons.forEach(function(button) {
    button.addEventListener("click", function() {
        selectedFeedbackRating = button.dataset.rating;
        ratingButtons.forEach(function(item) {
            const selected = item === button;
            item.classList.toggle("selected", selected);
            item.setAttribute("aria-pressed", String(selected));
        });
        feedbackSupportMessage.classList.add("hidden");
        feedbackSupportMessage.classList.remove("error");
        feedbackSupportMessage.replaceChildren();
    });
});

submitFeedbackBtn.addEventListener("click", submitFeedback);

endChatButton.addEventListener("click", function() {
    if (conversationStarted) {
        endConversation();
    }
});

fetchConversationStatus().catch(function(error) {
    showConversationStartError(error);
});

// ======================================================
// ADD MESSAGE
// ======================================================

function addMessage(message, type) {

    const messageDiv = document.createElement("div");

    messageDiv.classList.add("message");

    if (type === "user") {
        messageDiv.classList.add("user-message");
    } else {
        messageDiv.classList.add("bot-message");
    }

    const paragraph = document.createElement("p");
    if (type === "bot") {
        appendContactLinks(paragraph, message);
    } else {
        paragraph.textContent = message;
    }

    messageDiv.appendChild(paragraph);

    chatBody.appendChild(messageDiv);

    chatBody.scrollTop = chatBody.scrollHeight;
}

function appendContactLinks(container, message) {

    const contactPattern = /(contact@promotionz\.ai|\+91 90082 25122)/gi;
    let lastIndex = 0;
    let match;

    while ((match = contactPattern.exec(message)) !== null) {
        container.appendChild(
            document.createTextNode(message.slice(lastIndex, match.index))
        );

        const link = document.createElement("a");
        link.textContent = match[0];
        link.href = match[0].toLowerCase() === "contact@promotionz.ai"
            ? "mailto:contact@promotionz.ai"
            : (window.whatsappSupportUrl || "tel:+919008225122");
        if (match[0].toLowerCase() === "contact@promotionz.ai") {
            link.setAttribute("aria-label", "Email Promotionz.AI");
            link.addEventListener("click", function(event) {
                if (!/Android|iPhone|iPad|iPod/i.test(navigator.userAgent)) {
                    return;
                }

                event.preventDefault();
                let fallbackTimer;
                const clearFallback = function() {
                    clearTimeout(fallbackTimer);
                    document.removeEventListener("visibilitychange", handleAppSwitch);
                    window.removeEventListener("blur", handleAppSwitch);
                };
                const handleAppSwitch = function() {
                    if (document.visibilityState === "hidden" || document.hidden) {
                        clearFallback();
                    }
                };

                document.addEventListener("visibilitychange", handleAppSwitch);
                window.addEventListener("blur", handleAppSwitch);
                window.location.href = "googlegmail://co?to=contact%40promotionz.ai";
                fallbackTimer = setTimeout(function() {
                    clearFallback();
                    if (!document.hidden) {
                        window.location.href = "mailto:contact@promotionz.ai";
                    }
                }, 1200);
            });
        } else {
            link.setAttribute("aria-label", "Contact Promotionz.AI");
        }
        container.appendChild(link);
        if (match[0].toLowerCase() === "+91 90082 25122" && window.whatsappSupportUrl) {
            container.appendChild(document.createTextNode(" (or "));
            const whatsappLink = document.createElement("a");
            whatsappLink.textContent = "contact us on WhatsApp";
            whatsappLink.href = window.whatsappSupportUrl || "#";
            whatsappLink.target = "_blank";
            whatsappLink.rel = "noopener noreferrer";
            whatsappLink.setAttribute("aria-label", "Contact Promotionz.AI on WhatsApp");
            container.appendChild(whatsappLink);
            container.appendChild(document.createTextNode(")"));
        }
        lastIndex = contactPattern.lastIndex;
    }

    container.appendChild(document.createTextNode(message.slice(lastIndex)));
}

function showTypingIndicator() {
    const typingDiv = document.createElement("div");

    typingDiv.classList.add("message", "bot-message");
    typingDiv.id = "typingIndicator";

    const paragraph = document.createElement("p");
    paragraph.textContent = "Promotionz.AI is typing...";

    typingDiv.appendChild(paragraph);
    chatBody.appendChild(typingDiv);

    chatBody.scrollTop = chatBody.scrollHeight;
}

function removeTypingIndicator() {
    const typingDiv = document.getElementById("typingIndicator");

    if (typingDiv) {
        typingDiv.remove();
    }
}

// ======================================================
// ADD OPTIONS
// ======================================================

function addOptions(options) {

    const optionsDiv = document.createElement("div");

    optionsDiv.classList.add("quick-replies");

    options.forEach(function(option) {

        const button = document.createElement("button");

        button.classList.add("quick-btn");

        button.textContent = option;

        button.addEventListener("click", function() {
            if (!conversationStarted) {
                return;
            }

            addMessage(option, "user");

            optionsDiv.remove();

            handleOption(option);

        });

        optionsDiv.appendChild(button);
    });

    chatBody.appendChild(optionsDiv);

    chatBody.scrollTop = chatBody.scrollHeight;
}


// ======================================================
// SEND MESSAGE
// ======================================================

function sendMessage() {
    if (!conversationStarted) {
        return;
    }

    const message = userInput.value.trim();

    if (message === "") {
        return;
    }

    updateConversationActivity();
    addMessage(message, "user");

    userInput.value = "";

    // ==================================================
    // LEAD CAPTURE
    // ==================================================

    if (leadStep !== null) {
        handleLeadInput(message);
        return;
    }

    // ==================================================
    // WEBSITE AUDIT
    // ==================================================

    if (auditStep !== null) {
        handleAuditInput(message);
        return;
    }

    // ============
    // ======================================
    // NORMAL FAQ
    // ==================================================

    const generation = conversationGeneration;
    chatResponseQueue = chatResponseQueue
        .then(function() {
            return answerUserQuestion(message, generation);
        })
        .catch(function(error) {
            console.error("Chat response queue failed:", error);
        });
}
// ======================================================
// ANSWER USER QUESTION
// ======================================================

async function answerUserQuestion(message, generation) {

    try {

        const response = await fetch("/api/chat/", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": getCsrfToken()
            },
            body: JSON.stringify({
                message: message
            })
        });

        const data = await response.json();
        if (generation !== conversationGeneration) {
            return;
        }
        if (!response.ok || data.error) {

            addMessage(
                data.error || "Sorry, something went wrong.",
                "bot"
            );

            return;
        }

        if (data.reply) {
            addMessage(data.reply, "bot");
        }

        // Show options if backend sends them
        if (
            Array.isArray(data.options) &&
            data.options.length > 0
        ) {
            addOptions(data.options);
        }

    } catch (error) {
        if (generation !== conversationGeneration) {
            return;
        }
        console.error("Chatbot error:", error);

        addMessage(
            "Sorry, I couldn't connect to the chatbot. Please try again.",
            "bot"
        );
    }
}
// ======================================================
// SEND BUTTON + ENTER KEY
// ======================================================

sendButton.addEventListener("click", sendMessage);

userInput.addEventListener("keydown", function(event) {
    if (event.key === "Enter") {
        sendMessage();
    }
});

// ======================================================
// INITIAL BUTTONS
// ======================================================

function bindQuickButtons() {
    document.querySelectorAll(".quick-btn").forEach(function(button) {
        button.addEventListener("click", function() {
            if (!conversationStarted) {
                return;
            }

            const selectedOption = button.textContent.trim();

            updateConversationActivity();
            addMessage(selectedOption, "user");

            const parent = button.closest(".quick-replies");
            if (parent) {
                parent.remove();
            }

            handleOption(selectedOption);
        });
    });
}

bindQuickButtons();


// ======================================================
// HANDLE BUTTON OPTIONS
// ======================================================

function handleOption(option) {
    const generation = conversationGeneration;
    setTimeout(function() {
        if (generation !== conversationGeneration || !conversationStarted) {
            return;
        }

        // ==================================================
        // WEBSITE
        // ==================================================

        if (
            option === "🌐 Website" ||
            option === "Website"
        ) {

            addMessage(
                "Great! Are you looking for a new website or do you want to improve your existing website?",
                "bot"
            );

            addOptions([
                "New Website",
                "Improve Existing Website"
            ]);
        }


        // ==================================================
        // NEW WEBSITE
        // ==================================================

        else if (option === "New Website") {

            addMessage(
                "Great! What type of business do you have?",
                "bot"
            );

            addOptions([
                "Manufacturing / B2B",
                "Healthcare / Hospital",
                "Education",
                "Restaurant / Wellness",
                "Other"
            ]);
        }


        // ==================================================
        // EXISTING WEBSITE
        // ==================================================

        else if (option === "Improve Existing Website") {

            addMessage(
                "Sure! What would you mainly like to improve on your existing website?",
                "bot"
            );

            addOptions([
                "Design & User Experience",
                "Mobile Responsiveness",
                "Website Speed",
                "SEO & Visibility",
                "Lead Generation"
            ]);
        }


        // ==================================================
        // BUSINESS TYPE
        // ==================================================

        else if (
            option === "Manufacturing / B2B" ||
            option === "Healthcare / Hospital" ||
            option === "Education" ||
            option === "Restaurant / Wellness" ||
            option === "Other"
        ) {

            addMessage(
                "Thanks! What is the main goal you want your new website to achieve?",
                "bot"
            );

            addOptions([
                "Generate More Leads",
                "Build Online Presence",
                "Showcase Products / Services",
                "Get More Enquiries"
            ]);
        }


        // ==================================================
        // WEBSITE GOALS
        // ==================================================

        else if (
            option === "Generate More Leads" ||
            option === "Build Online Presence" ||
            option === "Showcase Products / Services" ||
            option === "Get More Enquiries"
        ) {

            addMessage(
                "Excellent! A well-planned website can help your business attract visitors, communicate your services clearly, and generate enquiries.",
                "bot"
            );

            addAuditOptions();
        }


        // ==================================================
        // EXISTING WEBSITE OPTIONS
        // ==================================================

        else if (
            option === "Design & User Experience" ||
            option === "Mobile Responsiveness" ||
            option === "Website Speed" ||
            option === "SEO & Visibility"
        ) {

            addMessage(
                "Improving this area can create a better website experience and help visitors find and understand your business more easily.",
                "bot"
            );

            addAuditOptions();
        }


        // ==================================================
        // WEBSITE LEAD GENERATION
        // ==================================================

        else if (option === "Lead Generation") {

            addMessage(
                "We can help improve your website's ability to turn visitors into enquiries through better calls-to-action and lead-capture opportunities.",
                "bot"
            );

            addAuditOptions();
        }


        // ==================================================
        // SEO / AEO
        // ==================================================

        else if (
            option === "🔍 SEO / AEO" ||
            option === "SEO / AEO"
        ) {

            addMessage(
                "Great! What would you mainly like to improve?",
                "bot"
            );

            addOptions([
                "Google Search",
                "Local SEO",
                "AI Search / AEO"
            ]);
        }


        // ==================================================
        // GOOGLE SEARCH
        // ==================================================

        else if (option === "Google Search") {

            addMessage(
                "We can help improve your website's traditional SEO so your business can become more visible in Google search.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // LOCAL SEO
        // ==================================================

        else if (option === "Local SEO") {

            addMessage(
                "Local SEO focuses on improving your visibility when potential customers search for businesses and services in their area.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // AI SEARCH
        // ==================================================

        else if (option === "AI Search / AEO") {

            addMessage(
                "AEO, or Answer Engine Optimization, focuses on making your business information easier for AI-powered search and answer systems to understand.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // LEAD GENERATION
        // ==================================================

        else if (
            option === "📈 Lead Generation" ||
            option === "Lead Generation"
        ) {

            addMessage(
                "Great! What is your main lead-generation challenge?",
                "bot"
            );

            addOptions([
                "More Enquiries",
                "Better Conversions",
                "Automate Leads"
            ]);
        }


        // ==================================================
        // MORE ENQUIRIES
        // ==================================================

        else if (option === "More Enquiries") {

            addMessage(
                "We can help create a practical lead-generation system focused on attracting and capturing relevant enquiries.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // BETTER CONVERSIONS
        // ==================================================

        else if (option === "Better Conversions") {

            addMessage(
                "Improving conversions makes it easier for interested visitors to understand your offer and take action.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // AUTOMATE LEADS
        // ==================================================

        else if (option === "Automate Leads") {

            addMessage(
                "Lead automation can help capture enquiries, organize leads, and support follow-ups.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // PAID ADS
        // ==================================================

        else if (
            option === "📢 Paid Ads" ||
            option === "Paid Ads"
        ) {

            addMessage(
                "Great! Which type of paid advertising are you interested in?",
                "bot"
            );

            addOptions([
                "Google Ads",
                "Social Media Ads",
                "Both"
            ]);
        }


        // ==================================================
        // GOOGLE ADS
        // ==================================================

        else if (option === "Google Ads") {

            addMessage(
                "Google Ads can help businesses reach people who are actively searching for relevant products or services.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // SOCIAL MEDIA ADS
        // ==================================================

        else if (option === "Social Media Ads") {

            addMessage(
                "Social media advertising can help businesses reach relevant audiences across social platforms.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // BOTH ADS
        // ==================================================

        else if (option === "Both") {

            addMessage(
                "Using both search and social advertising can provide multiple ways to reach potential customers.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // WHATSAPP / CRM
        // ==================================================

        else if (
            option === "💬 WhatsApp / CRM" ||
            option === "WhatsApp / CRM"
        ) {

            addMessage(
                "Great! What would you like to automate with WhatsApp or CRM?",
                "bot"
            );

            addOptions([
                "WhatsApp Responses",
                "Lead Capture",
                "Notifications",
                "Follow-ups"
            ]);
        }


        // ==================================================
        // WHATSAPP RESPONSES
        // ==================================================

        else if (option === "WhatsApp Responses") {

            addMessage(
                "Automated WhatsApp responses can help your business respond to customer questions quickly and consistently.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // LEAD CAPTURE
        // ==================================================

        else if (option === "Lead Capture") {

            addMessage(
                "Lead capture automation can collect customer enquiries and organize the information for follow-up.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // NOTIFICATIONS
        // ==================================================

        else if (option === "Notifications") {

            addMessage(
                "Automated notifications can keep your team informed about new enquiries, customer actions, and important updates.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // FOLLOW-UPS
        // ==================================================

        else if (option === "Follow-ups") {

            addMessage(
                "Automated follow-ups can help businesses stay connected with potential customers and reduce missed opportunities.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // AI SOLUTIONS
        // ==================================================

        else if (
            option === "🤖 AI Solutions" ||
            option === "AI Solutions"
        ) {

            addMessage(
                "Great! What would you like an AI solution to help with?",
                "bot"
            );

            addOptions([
                "Customer Support",
                "Lead Handling",
                "WhatsApp Automation",
                "Business Automation"
            ]);
        }


        // ==================================================
        // CUSTOMER SUPPORT
        // ==================================================

        else if (option === "Customer Support") {

            addMessage(
                "AI-powered customer support can help businesses answer common questions and provide assistance around the clock.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // LEAD HANDLING
        // ==================================================

        else if (option === "Lead Handling") {

            addMessage(
                "AI can help qualify leads, collect important information, and support your team during the lead-handling process.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // WHATSAPP AUTOMATION
        // ==================================================

        else if (option === "WhatsApp Automation") {

            addMessage(
                "AI-powered WhatsApp automation can help businesses handle customer conversations, enquiries, and follow-ups more efficiently.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // BUSINESS AUTOMATION
        // ==================================================

        else if (option === "Business Automation") {

            addMessage(
                "AI business automation can reduce repetitive work and help streamline customer and lead-related processes.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // BRANDING
        // ==================================================

        else if (
            option === "🎨 Branding" ||
            option === "Branding"
        ) {

            addMessage(
                "Great! What are you looking for?",
                "bot"
            );

            addOptions([
                "Brand Identity",
                "Brand Strategy",
                "Improve Existing Brand"
            ]);
        }


        // ==================================================
        // BRAND IDENTITY
        // ==================================================

        else if (option === "Brand Identity") {

            addMessage(
                "A strong brand identity helps your business create a professional and memorable impression through consistent visuals, messaging, and positioning.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // BRAND STRATEGY
        // ==================================================

        else if (option === "Brand Strategy") {

            addMessage(
                "A clear brand strategy helps define your positioning, target audience, messaging, and overall direction.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // IMPROVE BRAND
        // ==================================================

        else if (option === "Improve Existing Brand") {

            addMessage(
                "We can help strengthen your existing brand by improving its visual identity, messaging, consistency, and digital presence.",
                "bot"
            );

            addActionOptions();
        }


        // ==================================================
        // FREE WEBSITE AUDIT
        // ==================================================

       else if (
    option === "🆓 Free Website Audit" ||
    option === "Free Website Audit" ||
    option === "Yes, Start Free Audit"
) {

    auditStep = "url";
    auditUrl = "";

    addMessage(
        "Great! Let's get started with your Free Website Audit. 🔍",
        "bot"
    );

    addMessage(
        "Please enter your website URL.\n\nExample: https://example.com",
        "bot"
    );

    userInput.focus();
}

        // ==================================================
        // TALK TO TEAM
        // ==================================================

        else if (
            option === "👤 Talk to Team" ||
            option === "Talk to Team" ||
            option === "Talk to Our Team"
        ) {

            showTeamContactDetails();
        }


        // ==================================================
        // UNKNOWN OPTION
        // ==================================================

        else {

            addMessage(
                "I'm not sure how to handle that option. Please choose one of the available options.",
                "bot"
            );
        }

    }, 1000);
}





// ======================================================
// SUBMIT LEAD
// ======================================================

function submitLead() {
    const generation = conversationGeneration;
    addMessage(
        "Thank you! I'm submitting your details to our team...",
        "bot"
    );

    fetch("/api/save-lead/", {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": getCsrfToken()
        },
        body: JSON.stringify(leadData)
    })
    .then(function(response) {
        return response.json();
    })
    .then(function(data) {
        if (generation !== conversationGeneration) {
            return;
        }
        if (data.success) {

            addMessage(
                "Your details have been submitted successfully. Our team will contact you soon. 😊",
                "bot"
            );

            // ======================================================
            // WHATSAPP HANDOFF
            // ======================================================

            if (window.whatsappSupportUrl) {
                const message = `Hi Promotionz.AI team,

I just submitted an enquiry through the website chatbot.

Name: ${leadData.name}
Business: ${leadData.business_name}
Phone: ${leadData.phone}
Email: ${leadData.email}
Website: ${leadData.website}
Industry: ${leadData.industry}
City: ${leadData.city}
Requirement: ${leadData.requirement}`;
                const whatsappUrl = `${window.whatsappSupportUrl.split("?")[0]}?text=${encodeURIComponent(message)}`;
                window.open(whatsappUrl, "_blank");
            }

            // Clear lead data only AFTER creating WhatsApp message
            leadData = {};
            leadStep = null;

            // ======================================================
            // AFTER SUBMISSION OPTIONS
            // ======================================================

            addMessage(
                "Would you like to explore anything else?",
                "bot"
            );

            addOptions([
                "🆓 Free Website Audit",
                "🌐 Website",
                "🔍 SEO / AEO",
                "📈 Lead Generation"
            ]);

        } else {

            console.error("Lead submission failed:", data);

            addMessage(
                "Sorry, there was a problem submitting your details. Please try again.",
                "bot"
            );
        }

    })
    .catch(function(error) {
        if (generation !== conversationGeneration) {
            return;
        }
        console.error("Lead submission error:", error);

        addMessage(
            "Sorry, something went wrong while submitting your details. Please try again.",
            "bot"
        );

    });
}

// ======================================================
// TALK TO TEAM BUTTON
// ======================================================

function talkToTeam() {

    showTeamContactDetails();

}

function showTeamContactDetails() {

    addMessage(
        "You can reach the Promotionz.AI team at contact@promotionz.ai or call +91 90082 25122.",
        "bot"
    );

}

// ======================================================
// ACTION OPTIONS
// ======================================================

function addActionOptions() {

    addOptions([
        "Free Website Audit",
        "Talk to Our Team"
    ]);
}


// ======================================================
// AUDIT OPTIONS
// ======================================================

function addAuditOptions() {

    addMessage(
        "Would you like to start with our Free Website Audit?",
        "bot"
    );

    addOptions([
        "Yes, Start Free Audit",
        "Talk to Our Team"
    ]);
}

// ======================================================
// HANDLE LEAD INPUT
// ======================================================
function handleLeadInput(message) {

    const value = message.trim();

    // ==================================================
    // NAME
    // ==================================================

    if (leadStep === "name") {

        if (!/^[A-Za-z]+(?:[ '-][A-Za-z]+)*$/.test(value)) {

            addMessage(
                "Please enter a valid name using letters only. Example: Rakshitha",
                "bot"
            );

            return;
        }

        if (value.length < 2 || value.length > 50) {

            addMessage(
                "Please enter a valid name between 2 and 50 characters.",
                "bot"
            );

            return;
        }

        leadData.name = value;
        leadStep = "business_name";




        addMessage(
            "Thanks! What is your business name?",
            "bot"
        );

        return;
    }


    // ==================================================
    // BUSINESS NAME
    // ==================================================

    if (leadStep === "business_name") {

        if (value.length < 2 || value.length > 100) {

            addMessage(
                "Please enter a valid business name.",
                "bot"
            );

            return;
        }

        if (!/[A-Za-z0-9]/.test(value)) {

            addMessage(
                "Please enter a valid business name.",
                "bot"
            );

            return;
        }

        leadData.business_name = value;
        leadStep = "email";

        addMessage(
            "Great! What is your email address?",
            "bot"
        );

        return;
    }


    // ==================================================
    // EMAIL
    // ==================================================

    if (leadStep === "email") {

        const emailPattern =
            /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/;

        if (!emailPattern.test(value)) {

            addMessage(
                "That doesn't look like a valid email address. Please enter an email such as eam@gmail.com.",
                "bot"
            );

            return;
        }

        leadData.email = value;
        leadStep = "phone";

        addMessage(
            "What is your phone number? Please enter your country code without the + symbol, for example 919876543210.",
            "bot"
        );

        return;
    }


    // ==================================================
    // PHONE
    // ==================================================

    if (leadStep === "phone") {

        // Remove spaces, brackets and hyphens
        const phoneNumber = value.replace(/\D/g, "");

        if (phoneNumber.length < 7 || phoneNumber.length > 15) {

            addMessage(
                "Please enter a valid phone number with country code. Example: 919876543210",
                "bot"
            );

            return;
        }

        // Automatically add +
        leadData.phone = "+" + phoneNumber;

        leadStep = "website";

        addMessage(
            "What is your website URL? If you don't have one, type 'None'.",
            "bot"
        );

        return;
    }


    // ==================================================
    // WEBSITE
    // ==================================================

    if (leadStep === "website") {

        if (value.toLowerCase() === "none") {

            leadData.website = "None";
            leadStep = "industry";

            addMessage(
                "What industry is your business in?",
                "bot"
            );

            return;
        }

        let websiteURL;

        try {

            websiteURL = new URL(value);

        } catch (error) {

            addMessage(
                "Please enter a valid website URL starting with https:// or http://, or type 'None' if you don't have a website.",
                "bot"
            );

            return;
        }

        if (
            websiteURL.protocol !== "http:" &&
            websiteURL.protocol !== "https:"
        ) {

            addMessage(
                "Please enter a valid website URL starting with https:// or http://.",
                "bot"
            );

            return;
        }

        if (!websiteURL.hostname.includes(".")) {

            addMessage(
                "Please enter a complete website address. Example: https://example.com",
                "bot"
            );

            return;
        }

        leadData.website = value;
        leadStep = "industry";

        addMessage(
            "What industry is your business in?",
            "bot"
        );

        return;
    }


    // ==================================================
    // INDUSTRY
    // ==================================================

    if (leadStep === "industry") {

        if (value.length < 2 || value.length > 80) {

            addMessage(
                "Please enter a valid industry. Example: Food, Education, Healthcare, IT, Manufacturing.",
                "bot"
            );

            return;
        }

        if (!/[A-Za-z]/.test(value)) {

            addMessage(
                "Please enter an industry using meaningful text, for example Food, Education, Healthcare, or IT.",
                "bot"
            );

            return;
        }

        leadData.industry = value;
        leadStep = "city";

        addMessage(
            "Which city is your business located in?",
            "bot"
        );

        return;
    }


    // ==================================================
    // CITY
    // ==================================================

    if (leadStep === "city") {

        if (value.length < 2 || value.length > 80) {

            addMessage(
                "Please enter a valid city name. Example: Hassan or Bengaluru.",
                "bot"
            );

            return;
        }

        if (!/[A-Za-z]/.test(value)) {

            addMessage(
                "Please enter a valid city name using letters. Example: Hassan or Bengaluru.",
                "bot"
            );

            return;
        }

        leadData.city = value;
        leadStep = "requirement";

        addMessage(
            "Finally, what service or requirement would you like help with?",
            "bot"
        );

        return;
    }


    // ==================================================
    // REQUIREMENT
    // ==================================================

    if (leadStep === "requirement") {

        if (value.length < 3 || value.length > 500) {

            addMessage(
                "Please describe your requirement in a little more detail. For example: I need SEO for my business website.",
                "bot"
            );

            return;
        }

        if (!/[A-Za-z]/.test(value)) {

            addMessage(
                "Please describe what service or help you need, such as website development, SEO, paid ads, or automation.",
                "bot"
            );

            return;
        }

        leadData.requirement = value;

        submitLead();

        return;
    }
}
function startLeadCapture() {

    leadData = {};
    leadStep = "name";

    addMessage(
        "Sure! Let's connect you with our team. What is your name?",
        "bot"
    );

    userInput.focus();
}
// ======================================================
// HANDLE AUDIT INPUT
// ======================================================

function handleAuditInput(message) {

    if (auditStep === "url") {

        const url = message.trim();

        if (
            !url.startsWith("http://") &&
            !url.startsWith("https://")
        ) {
            addMessage(
                "Please enter a valid website URL starting with http:// or https://",
                "bot"
            );

            return;
        }

        auditUrl = url;
        auditStep = null;

        addMessage(
            "Perfect! 🔍 I'm checking your website now. Please wait...",
            "bot"
        );

        startWebsiteAudit(auditUrl);
    }
}


// ======================================================
// START WEBSITE AUDIT
// ======================================================

async function startWebsiteAudit(url) {
    const generation = conversationGeneration;
    console.log("Website submitted for audit:", url);

    try {

      const response = await fetch("/api/audit/", {
    method: "POST",
    headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCsrfToken()
    },
    body: JSON.stringify({
        website: url
    })
});

        const data = await response.json();
        if (generation !== conversationGeneration) {
            return;
        }
        // ==============================================
        // BACKEND ERROR
        // ==============================================

        if (!response.ok || data.error) {

            addMessage(
                "Sorry, I couldn't audit this website.\n\n" +
                (data.error || "Please try again."),
                "bot"
            );

            auditStep = "url";

            return;
        }

        // ==============================================
        // AUDIT RESULT
        // ==============================================

        let result =
            "🔍 WEBSITE AUDIT RESULT\n\n" +
            "🌐 Website: " + data.website + "\n" +
            "📊 Overall Score: " + data.score + "/100\n" +
            "🏆 Grade: " + data.grade + "\n\n" +
            data.remark;

        addMessage(result, "bot");

        // ==============================================
        // RECOMMENDATIONS
        // ==============================================

        if (
            Array.isArray(data.recommendations) &&
            data.recommendations.length > 0
        ) {

            let recommendationText =
                "💡 RECOMMENDATIONS\n\n";

            data.recommendations.forEach(function(item, index) {

                recommendationText +=
                    (index + 1) +
                    ". " +
                    item +
                    "\n";
            });

            addMessage(
                recommendationText,
                "bot"
            );
        }

        // ==============================================
        // AUDIT COMPLETED
        // ==============================================

        addMessage(
            "✅ Your free website audit is complete!\n\n" +
            "Would you like to talk to our team about improving your website?",
            "bot"
        );

        addOptions([
            "👤 Talk to Team",
            "🌐 Website"
        ]);

    }

    catch (error) {
        if (generation !== conversationGeneration) {
            return;
        }
        console.error(
            "Website audit error:",
            error
        );

        addMessage(
            "⚠️ I couldn't connect to the website audit service.\n\n" +
            "Please try again.",
            "bot"
        );




        auditStep = "url";
    }
}

// ======================================================
// KNOWLEDGE BASE
// ======================================================

const knowledgeBase = [

    // ==================================================
    // GENERAL
    // ==================================================

    {
        keywords: [
            "what is promotionz",
            "what is promotionz ai",
            "what does promotionz do",
            "what do you do",
            "what services do you provide",
            "services",
            "how can you help my business",
            "how can you help",
            "what can you help with"
        ],

        answer:
            "Promotionz.AI helps businesses grow through digital solutions such as website development, SEO/AEO, lead generation, paid advertising, WhatsApp/CRM automation, AI solutions, and branding.",

        options: [
            "🌐 Website",
            "🔍 SEO / AEO",
            "📈 Lead Generation",
            "📢 Paid Ads",
            "💬 WhatsApp / CRM",
            "🤖 AI Solutions",
            "🎨 Branding",
            "🆓 Free Website Audit",
            "👤 Talk to Team"
        ]
    },


    // ==================================================
    // WEBSITE
    // ==================================================

    {
        keywords: [
            "website",
            "web site",
            "web development",
            "web design",
            "build a website",
            "create a website",
            "new website",
            "website development",
            "need a website"
        ],

        answer:
            "Yes! Promotionz.AI provides professional website development and website improvement services. We can help with design, user experience, mobile responsiveness, website speed, SEO, and lead generation.",

        options: [
            "New Website",
            "Improve Existing Website",
            "Free Website Audit"
        ]
    },


    // ==================================================
    // NEW WEBSITE
    // ==================================================

    {
        keywords: [
            "new website",
            "build new website",
            "create new website",
            "website from scratch",
            "i need a new website",
            "want a new website"
        ],

        answer:
            "Absolutely! We can build a professional website based on your business, services, target customers, and goals.",

        options: [
            "Manufacturing / B2B",
            "Healthcare / Hospital",
            "Education",
            "Restaurant / Wellness",
            "Other"
        ]
    },


    // ==================================================
    // EXISTING WEBSITE
    // ==================================================

    {
        keywords: [
            "improve website",
            "improve my website",
            "existing website",
            "redesign website",
            "website redesign",
            "fix my website",
            "update my website",
            "website improvement"
        ],

        answer:
            "Sure! We can improve your existing website by focusing on design, user experience, mobile responsiveness, speed, SEO, and lead generation.",

        options: [
            "Design & User Experience",
            "Mobile Responsiveness",
            "Website Speed",
            "SEO & Visibility",
            "Lead Generation"
        ]
    },


    // ==================================================
    // SEO
    // ==================================================

    {
        keywords: [
            "seo",
            "search engine optimization",
            "search engine",
            "google ranking",
            "rank on google",
            "google visibility",
            "website ranking",
            "improve google ranking",
            "appear on google",
            "search visibility"
        ],

        answer:
            "Yes! Promotionz.AI provides SEO services to improve your website's visibility in search engines and help potential customers discover your business.",

        options: [
            "Google Search",
            "Local SEO",
            "AI Search / AEO"
        ]
    },


    // ==================================================
    // LOCAL SEO
    // ==================================================

    {
        keywords: [
            "local seo",
            "local search",
            "local ranking",
            "rank locally",
            "near me search",
            "google maps",
            "local business visibility"
        ],

        answer:
            "Local SEO helps your business become more visible when people search for products or services in their local area.",

        options: [
            "Free Website Audit",
            "Talk to Our Team"
        ]
    },


    // ==================================================
    // AEO
    // ==================================================

    {
        keywords: [
            "aeo",
            "answer engine optimization",
            "answer engine",
            "ai search",
            "ai search optimization",
            "appear in ai search",
            "chatgpt search",
            "ai visibility"
        ],

        answer:
            "AEO stands for Answer Engine Optimization. It focuses on making your business information easier for AI-powered search and answer systems to understand and surface.",

        options: [
            "Free Website Audit",
            "Talk to Our Team"
        ]
    },


    // ==================================================
    // LEAD GENERATION
    // ==================================================

    {
        keywords: [
            "lead generation",
            "generate leads",
            "get more leads",
            "more leads",
            "generate customers",
            "get customers",
            "customer enquiries",
            "more enquiries",
            "business leads"
        ],

        answer:
            "Promotionz.AI can help businesses attract, capture, organize, and follow up with potential customers through digital lead-generation solutions.",

        options: [
            "More Enquiries",
            "Better Conversions",
            "Automate Leads"
        ]
    },


    // ==================================================
    // PAID ADS
    // ==================================================

    {
        keywords: [
            "paid ads",
            "paid advertising",
            "online advertising",
            "digital advertising",
            "google ads",
            "facebook ads",
            "social media ads",
            "advertising campaign",
            "run ads"
        ],

        answer:
            "Yes! Paid advertising can help businesses reach relevant audiences and generate traffic, enquiries, and potential customers.",

        options: [
            "Google Ads",
            "Social Media Ads",
            "Both"
        ]
    },


    // ==================================================
    // GOOGLE ADS
    // ==================================================

    {
        keywords: [
            "google ads",
            "advertise on google",
            "google advertising",
            "search ads",
            "ppc",
            "pay per click"
        ],

        answer:
            "Google Ads can help your business reach people who are actively searching for relevant products or services.",

        options: [
            "Free Website Audit",
            "Talk to Our Team"
        ]
    },


    // ==================================================
    // SOCIAL MEDIA ADS
    // ==================================================

    {
        keywords: [
            "social media ads",
            "facebook advertising",
            "instagram advertising",
            "instagram ads",
            "facebook ads",
            "social advertising"
        ],

        answer:
            "Social media advertising can help businesses reach relevant audiences across social platforms and generate awareness, traffic, and enquiries.",

        options: [
            "Free Website Audit",
            "Talk to Our Team"
        ]
    },


    // ==================================================
    // WHATSAPP / CRM
    // ==================================================

    {
        keywords: [
            "whatsapp",
            "whatsapp automation",
            "crm",
            "customer relationship management",
            "automate whatsapp",
            "whatsapp business",
            "crm automation"
        ],

        answer:
            "Promotionz.AI can help automate WhatsApp and CRM-related processes such as customer responses, lead capture, notifications, and follow-ups.",

        options: [
            "WhatsApp Responses",
            "Lead Capture",
            "Notifications",
            "Follow-ups"
        ]
    }
];