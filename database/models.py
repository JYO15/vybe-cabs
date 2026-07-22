
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
Base=declarative_base()
class DatabaseManager:
    def __init__(self): self.engine=None; self.SessionLocal=None
    def connect(self,db_url=None):
        if db_url is None:
            p=os.path.join(os.path.dirname(__file__),"..","data","vybe.db")
            os.makedirs(os.path.dirname(p),exist_ok=True)
            db_url=f"sqlite:///{os.path.abspath(p)}"
        self.engine=create_engine(db_url,connect_args={"check_same_thread":False} if "sqlite" in db_url else {},pool_pre_ping=True)
        Base.metadata.create_all(self.engine)
        self.SessionLocal=sessionmaker(bind=self.engine,autocommit=False,autoflush=False)
db_manager=DatabaseManager()
