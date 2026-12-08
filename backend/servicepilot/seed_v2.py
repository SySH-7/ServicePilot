"""Install opt-in synthetic demo identities, policies and one review example."""
import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import hash_password
from .db import engine
from .knowledge import KnowledgeArticle, KnowledgeVersion, search_knowledge
from .models import Customer, CustomerCredential, Document, Staff, Ticket
from .operations import stage_operation
from .seed import DEMO_PASSWORD, install


def seed():
    if os.getenv("PILOT_SECURE_COOKIE", "").lower() in {"1", "true"}:
        raise SystemExit("Demo identities are disabled with secure deployment cookies.")
    with engine.begin() as connection, Session(
        bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False,
    ) as db:
        created = install(db)
        docs = db.scalars(select(Document).where(~select(KnowledgeArticle.id).where(
            KnowledgeArticle.legacy_document_id == Document.id,
        ).exists())).all()
        for doc in docs:
            article = KnowledgeArticle(
                workspace_id=doc.workspace_id, legacy_document_id=doc.id, title=doc.title,
                category="服务政策", status="published", revision=1, published_revision=1,
            )
            db.add(article)
            db.flush()
            db.add(KnowledgeVersion(
                article_id=article.id, revision=1, title=doc.title, category=doc.section,
                tags=doc.keywords, body=doc.excerpt,
            ))
        customer = None
        agent = db.scalar(select(Staff).where(Staff.email == "agent@servicepilot.demo"))
        if agent:
            customer = db.scalar(select(Customer).where(Customer.workspace_id == agent.workspace_id,
                                                        Customer.email == "lin.yao@customer.demo"))
            if customer and db.get(CustomerCredential, customer.id) is None:
                db.add(CustomerCredential(customer_id=customer.id, password_hash=hash_password(DEMO_PASSWORD)))
        if created and agent and customer:
            ticket = db.scalar(select(Ticket).where(Ticket.workspace_id == agent.workspace_id,
                                                    Ticket.customer_id == customer.id).with_for_update())
            evidence = search_knowledge(db, ticket.workspace_id, "暂停自动续费 订阅权益")
            stage_operation(db, ticket, agent, "pause_renewal", {}, "客户要求停止下期续费，现有权益保持到期。",
                            "synthetic-demo-pause-v2", evidence=evidence)
        db.commit()
    print("Synthetic ServicePilot V2 demo available.")


if __name__ == "__main__":
    seed()
