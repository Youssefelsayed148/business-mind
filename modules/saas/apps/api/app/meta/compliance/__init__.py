"""Meta platform compliance callbacks: deauthorize and data deletion (Phase D, D4c).

Channel lanes call `save_grant` on connect; nothing else here is a public interface.
"""

from app.meta.compliance.service import save_grant, subject_digest

__all__ = ["save_grant", "subject_digest"]
