
import logging,uuid
from datetime import datetime
from typing import Any,Dict,List
from enum import Enum
logger=logging.getLogger(__name__)
class EventPriority(str,Enum):
    LOW="low"; MEDIUM="medium"; HIGH="high"; CRITICAL="critical"
class EventStatus(str,Enum):
    PENDING="pending"; RESOLVED="resolved"; ESCALATED="escalated"
class OperationalEvent:
    def __init__(self,event_type,payload,priority=EventPriority.MEDIUM):
        self.event_id=str(uuid.uuid4()); self.event_type=event_type; self.payload=payload
        self.priority=priority; self.status=EventStatus.PENDING
        self.created_at=datetime.utcnow(); self.resolution=None; self.actions_taken=[]
    def to_dict(self): return {"event_id":self.event_id,"event_type":self.event_type,"priority":self.priority,"status":self.status,"payload":self.payload,"actions_taken":self.actions_taken,"resolution":self.resolution,"created_at":self.created_at.isoformat()}
class EventEngine:
    def __init__(self): self._log=[]; self._active={}
    def emit(self,event_type,payload,priority=EventPriority.MEDIUM):
        ev=OperationalEvent(event_type,payload,priority); self._log.append(ev)
        ev.resolution=f"Event {event_type} logged and processed."; ev.status=EventStatus.RESOLVED
        ev.resolved_at=datetime.utcnow(); return ev
    def get_active_events(self): return [e.to_dict() for e in self._active.values()]
    def get_event_log(self,limit=50): return [e.to_dict() for e in self._log[-limit:]]
    def get_critical_events(self): return [e.to_dict() for e in self._log if e.priority==EventPriority.CRITICAL]
event_engine=EventEngine()
