from django.contrib import admin

from .models import (
    LearningGoal,
    LearningMilestone,
    LearningResource,
    Profile,
    SessionBooking,
    SessionReview,
    Skill,
    SkillCreditTransaction,
    SkillOffering,
    StudyGroup,
    StudyGroupInvitation,
)


@admin.register(Skill)
class SkillAdmin(admin.ModelAdmin):
    list_display = ("name", "category")
    search_fields = ("name", "category")
    list_filter = ("category",)


@admin.register(SkillOffering)
class SkillOfferingAdmin(admin.ModelAdmin):
    list_display = ("user", "skill", "level", "years_experience")
    list_filter = ("level", "skill__category")
    search_fields = ("user__username", "skill__name")


@admin.register(SessionBooking)
class SessionBookingAdmin(admin.ModelAdmin):
    list_display = ("skill", "learner", "mentor", "scheduled_for", "status")
    list_filter = ("status", "skill")
    search_fields = ("learner__username", "mentor__username", "skill__name")


admin.site.register(Profile)
admin.site.register(LearningGoal)
admin.site.register(LearningMilestone)
admin.site.register(LearningResource)
admin.site.register(SessionReview)
admin.site.register(StudyGroup)
admin.site.register(StudyGroupInvitation)


@admin.register(SkillCreditTransaction)
class SkillCreditTransactionAdmin(admin.ModelAdmin):
    list_display = ("user", "transaction_type", "amount", "booking", "created_at")
    list_filter = ("transaction_type", "created_at")
    search_fields = ("user__username", "booking__skill__name")
    readonly_fields = ("user", "booking", "transaction_type", "amount", "created_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
