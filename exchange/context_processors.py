from django.db.models import Q

from .models import ChatConversation, ChatMessage, SkillCreditTransaction


def unread_chat_messages(request):
    if not request.user.is_authenticated:
        return {"unread_chat_count": 0}

    unread_count = (
        ChatMessage.objects.filter(
            Q(conversation__participant_one=request.user)
            | Q(conversation__participant_two=request.user),
            conversation__status=ChatConversation.ACCEPTED,
            read_at__isnull=True,
        )
        .exclude(sender=request.user)
        .count()
    )
    return {"unread_chat_count": unread_count}


def skill_credit_balance(request):
    if not request.user.is_authenticated:
        return {"skill_credit_balance": 0}
    return {
        "skill_credit_balance": SkillCreditTransaction.balance_for(request.user),
    }
