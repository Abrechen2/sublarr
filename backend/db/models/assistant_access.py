"""Scoped connector credentials and short-lived user approvals."""

from extensions import db


class Connector(db.Model):
    __tablename__ = "assistant_connectors"
    id = db.Column(db.String(32), primary_key=True)
    label = db.Column(db.String(80), nullable=False)
    role = db.Column(db.String(16), nullable=False)
    digest = db.Column(db.String(64), nullable=False, unique=True)
    expires = db.Column(db.BigInteger, nullable=False)
    last_used = db.Column(db.BigInteger, nullable=True)
    revoked = db.Column(db.Boolean, nullable=False, default=False)


class Proposal(db.Model):
    __tablename__ = "assistant_proposals"
    id = db.Column(db.String(32), primary_key=True)
    owner = db.Column(
        db.String(32), db.ForeignKey("assistant_connectors.id"), nullable=False, index=True
    )
    path = db.Column(db.Text, nullable=False)
    fingerprint = db.Column(db.String(64), nullable=False)
    language = db.Column(db.String(64), nullable=False)
    expires = db.Column(db.BigInteger, nullable=False)
    status = db.Column(db.String(24), nullable=False, default="pending")
