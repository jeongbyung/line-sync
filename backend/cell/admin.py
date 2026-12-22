from django.contrib import admin

from .models import (ActionNote, AmrIncident, EquipmentEvent, FasteningResult, Handover, HandoverComment, IncidentAction,
                     Lot, Part, SupplyTask, WorkOrder)

for m in (Part, Lot, WorkOrder, SupplyTask, EquipmentEvent, FasteningResult, ActionNote, Handover, HandoverComment,
          AmrIncident, IncidentAction):
    admin.site.register(m)
