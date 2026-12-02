from .auth_exceptions import AccountDisabledError
from .exceptions import (
    InsufficientFundsError,
    NotFoundError,
    SelfTransferError,
)

TRANSFER_ERRORS: dict[type[Exception], str] = {
    NotFoundError: "Получатель с таким email не найден. Попросите клиента проверить адрес.",
    SelfTransferError: "Нельзя перевести деньги на собственный счёт.",
    InsufficientFundsError: "На счёте клиента недостаточно средств для этого перевода.",
    AccountDisabledError: "Счёт клиента заблокирован, переводы недоступны.",
}
