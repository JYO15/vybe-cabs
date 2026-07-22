
import os,logging
from typing import Dict,List
from datetime import datetime
logger=logging.getLogger(__name__)
DRY_RUN=not (os.getenv("TWILIO_ACCOUNT_SID","") and os.getenv("TWILIO_AUTH_TOKEN",""))
class NotificationService:
    def __init__(self): self._log=[]
    def send_sms(self,to,msg,context=""):
        self._log.append({"channel":"sms","to":to,"context":context,"msg":msg[:80],"ts":datetime.utcnow().isoformat()})
        if DRY_RUN: logger.info("[DRY SMS] to=%s ctx=%s",to,context); return True
        try:
            from twilio.rest import Client
            Client(os.getenv("TWILIO_ACCOUNT_SID"),os.getenv("TWILIO_AUTH_TOKEN")).messages.create(body=msg,from_=os.getenv("TWILIO_FROM_NUMBER"),to=to)
            return True
        except Exception as e: logger.error("SMS failed: %s",e); return False
    def get_stats(self): return {"total":len(self._log),"dry_run":DRY_RUN}
    def get_notification_log(self,n=50): return self._log[-n:]
    def send_bulk_duty_notifications(self,duties,fleet_df,emp_df,routes): return {"driver_notifications":0,"employee_notifications":0,"mode":"dry_run"}
notification_service=NotificationService()
