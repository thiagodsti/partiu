"""
Received emails feature package: what happened to each mail a person sent to
their Partiu address.

Layering (routes -> service -> repository -> database):
  routes.py      - FastAPI router; only HTTP concerns
  dto.py         - response models at the HTTP boundary
  repository.py  - ReceivedEmailRepository: the `received_emails` table
  service.py     - ReceivedEmailService: recording outcomes, the list, the
                   address to forward to

``sync/pipeline._process_emails`` records an outcome for every mail it was
told came in on purpose (``log_received``): mail routed to a user's address,
mail the collector got at its own address, and SMTP forwards.
"""

from .service import Outcome, received_email_service

__all__ = ["Outcome", "received_email_service"]
