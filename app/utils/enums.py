import enum


class MessageRole(enum.StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class OutboxEventType(enum.StrEnum):
    TRANSFER_COMPLETED = "transfer.completed"


class PendingActionKind(enum.StrEnum):
    TRANSFER = "transfer"


class PendingActionStatus(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    DONE = "done"


class RateLimitScope(enum.StrEnum):
    LOGIN = "login"
    MESSAGES = "messages"


class Node(enum.StrEnum):
    AGENT = "agent"
    TOOLS = "tools"


class Decision(enum.StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


DECISION_TO_STATUS = {
    Decision.APPROVE: PendingActionStatus.APPROVED,
    Decision.REJECT: PendingActionStatus.REJECTED,
}
