from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("mentors/", views.mentor_list, name="mentor-list"),
    path("mentors/<int:user_id>/", views.mentor_detail, name="mentor-detail"),
    path("mentors/<int:user_id>/book/", views.book_session, name="book-session"),
    path("sessions/", views.sessions, name="sessions"),
    path("sessions/calendar/", views.session_calendar, name="session-calendar"),
    path("sessions/<int:booking_id>/action/", views.session_action, name="session-action"),
    path("sessions/<int:booking_id>/review/", views.review_session, name="review-session"),
    path("credits/", views.credits, name="credits"),
    path("study-groups/", views.study_groups, name="study-groups"),
    path(
        "study-groups/invitations/<int:invitation_id>/action/",
        views.study_group_invitation_action,
        name="study-group-invitation-action",
    ),
    path(
        "study-groups/<int:group_id>/cancel/",
        views.cancel_study_group,
        name="cancel-study-group",
    ),
    path("chat/", views.chat_home, name="chat-home"),
    path("connections/", views.connections, name="connections"),
    path("chat/request/<int:user_id>/", views.request_chat, name="request-chat"),
    path("chat/requests/<int:conversation_id>/action/", views.chat_request_action, name="chat-request-action"),
    path("chat/conversations/<int:conversation_id>/", views.chat_conversation, name="chat-conversation"),
    path("chat/conversations/<int:conversation_id>/updates/", views.chat_updates, name="chat-updates"),
    path("chat/attachments/<int:message_id>/", views.chat_attachment, name="chat-attachment"),
    path("goals/", views.goals, name="goals"),
    path("goals/<int:goal_id>/path/", views.learning_path, name="learning-path"),
    path(
        "goals/<int:goal_id>/milestones/<int:milestone_id>/toggle/",
        views.toggle_learning_milestone,
        name="toggle-learning-milestone",
    ),
    path(
        "goals/<int:goal_id>/milestones/<int:milestone_id>/delete/",
        views.delete_learning_milestone,
        name="delete-learning-milestone",
    ),
    path("goals/<int:goal_id>/edit/", views.edit_goal, name="edit-goal"),
    path("goals/<int:goal_id>/delete/", views.delete_goal, name="delete-goal"),
    path("profile/", views.profile, name="profile"),
    path("profile/availability/add/", views.add_weekly_availability, name="availability-slot-add"),
    path(
        "profile/availability/<int:slot_id>/delete/",
        views.delete_weekly_availability,
        name="availability-slot-delete",
    ),
    path("profiles/<int:user_id>/photo/", views.profile_photo, name="profile-photo"),
]
