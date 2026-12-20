import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class Lead(models.Model):
    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=20)
    email = models.EmailField()
    website = models.URLField(blank=True)
    business_name = models.CharField(max_length=150, blank=True)
    industry = models.CharField(max_length=100, blank=True)
    city = models.CharField(max_length=100, blank=True)
    requirement = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Conversation(models.Model):
    STATUS_ACTIVE = "active"
    STATUS_COMPLETED = "completed"
    STATUS_FEEDBACK_SUBMITTED = "feedback_submitted"

    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_FEEDBACK_SUBMITTED, "Feedback submitted"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session_key = models.CharField(max_length=40, db_index=True, blank=True, null=True)
    status = models.CharField(
        max_length=32,
        choices=STATUS_CHOICES,
        default=STATUS_ACTIVE,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    last_activity = models.DateTimeField(default=timezone.now, db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    feedback_submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["session_key", "status"]),
            models.Index(fields=["status", "last_activity"]),
        ]

    def __str__(self):
        return str(self.id)

    def mark_activity(self, timestamp=None):
        self.last_activity = timestamp or timezone.now()
        self.save(update_fields=["last_activity"])

    def is_inactive(self, inactivity_seconds=120):
        if self.status != self.STATUS_ACTIVE:
            return False
        return (timezone.now() - self.last_activity).total_seconds() >= inactivity_seconds

    def complete(self, timestamp=None):
        if self.status != self.STATUS_ACTIVE:
            return False
        self.status = self.STATUS_COMPLETED
        self.completed_at = timestamp or timezone.now()
        self.save(update_fields=["status", "completed_at"])
        return True

    def mark_feedback_submitted(self, timestamp=None):
        self.status = self.STATUS_FEEDBACK_SUBMITTED
        self.feedback_submitted_at = timestamp or timezone.now()
        self.save(update_fields=["status", "feedback_submitted_at"])


class ConversationFeedback(models.Model):
    RATING_EXCELLENT = "excellent"
    RATING_GOOD = "good"
    RATING_AVERAGE = "average"
    RATING_POOR = "poor"

    RATING_CHOICES = [
        (RATING_EXCELLENT, "Excellent"),
        (RATING_GOOD, "Good"),
        (RATING_AVERAGE, "Average"),
        (RATING_POOR, "Poor"),
    ]

    conversation = models.OneToOneField(
        Conversation,
        on_delete=models.CASCADE,
        related_name="feedback",
        db_index=True,
    )
    rating = models.CharField(max_length=16, choices=RATING_CHOICES)
    comment = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(rating__in=[
                    "excellent",
                    "good",
                    "average",
                    "poor",
                ]),
                name="conversation_feedback_valid_rating",
            )
        ]

    def clean(self):
        super().clean()
        valid_ratings = {choice[0] for choice in self.RATING_CHOICES}
        if self.rating not in valid_ratings:
            raise ValidationError({"rating": "Invalid rating selected."})
        if len(self.comment or "") > 1000:
            raise ValidationError({"comment": "Comment must be 1000 characters or fewer."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
        self.conversation.mark_feedback_submitted()

    def __str__(self):
        return f"{self.conversation_id}: {self.rating}"