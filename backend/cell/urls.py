from django.urls import path

from . import incidents, sim_map, sim_stream, views

urlpatterns = [
    path("dashboard/", views.dashboard),
    # 시뮬레이션 2D 지도 (관제 브리지 → 웹)
    path("sim/layout/", sim_map.sim_layout),
    path("sim/state/", sim_map.sim_state),
    # Isaac Sim 화면 스트리밍 연결 (영상은 송출 PC → 브라우저로 직접)
    path("sim/stream/", sim_stream.sim_stream),
    path("sim/stream/offers/", sim_stream.sim_stream_offers),
    path("sim/stream/offers/<str:offer_id>/", sim_stream.sim_stream_offer),
    # 공급 작업 · 배차
    # AMR 고장 대응
    path("incidents/", incidents.incidents),
    path("incidents/summary/", incidents.incident_summary),
    path("incidents/<int:pk>/", incidents.incident_detail),
    path("incidents/<int:pk>/actions/", incidents.incident_actions),
    path("incident-actions/", incidents.action_list),
    path("incident-actions/<int:pk>/", incidents.action_detail),
    path("sim/faults/", incidents.demo_faults),
    path("supply-tasks/", views.supply_tasks),
    path("supply-tasks/<int:pk>/", views.supply_task_detail),
    path("supply-tasks/<int:pk>/events/", views.supply_task_events),
    path("dispatches/", views.dispatches),
    # 작업지시
    path("work-orders/", views.work_orders),
    path("work-orders/<str:code>/", views.work_order_detail),
    path("work-orders/<str:code>/events/", views.work_order_events),
    path("work-orders/<str:code>/notes/", views.work_order_notes),
    path("work-orders/<str:code>/similar-fastenings/", views.work_order_similar_fastenings),
    # 실데이터
    path("kit-jobs/", views.kit_jobs),
    path("kit-jobs/summary/", views.kit_jobs_summary),
    path("screw-runs/", views.screw_runs),
    path("screw-runs/<int:pk>/", views.screw_run_detail),
    path("defect-classes/", views.defect_classes),
    # 추천 · 관심 항목
    path("recommendations/", views.recommendations),
    path("recommendations/supply-risk/", views.recommend_supply),
    path("recommendations/fastening-review/", views.recommend_fastening),
    path("me/interests/", views.my_interests),
    path("me/interests/<int:pk>/", views.my_interest_detail),
    # 외부 API
    path("videos/", views.video_list),
    # 추적
    path("trace/", views.trace),
    # 커뮤니티
    path("handovers/", views.handovers),
    path("handovers/<int:pk>/", views.handover_detail),
    path("handovers/<int:pk>/comments/", views.handover_comments),
    path("handovers/<int:pk>/comments/<int:comment_pk>/", views.handover_comment_detail),
    path("handovers/<int:pk>/likes/", views.handover_likes),
    path("ai-reports/", views.ai_reports),
    # 사용자
    path("users/<str:username>/", views.user_detail),
    path("users/<str:username>/followers/", views.user_followers),
]
