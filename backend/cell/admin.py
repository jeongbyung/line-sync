from django.contrib import admin

from .models import (ActionNote, EquipmentEvent, FasteningResult, Handover, HandoverComment, Lot, Part, SupplyTask,
                     WorkOrder)

for m in (Part, Lot, WorkOrder, SupplyTask, EquipmentEvent, FasteningResult, ActionNote, Handover, HandoverComment):
    admin.site.register(m)
