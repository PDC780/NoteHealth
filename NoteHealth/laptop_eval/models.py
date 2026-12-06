from dataclasses import dataclass, asdict
from datetime import date
import math
from urllib.parse import urlparse


def number(value, name, low=0, high=10_000_000):
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: требуется число") from None
    if not math.isfinite(result) or not low <= result <= high:
        raise ValueError(f"{name}: допустимо от {low} до {high}")
    return result


def norm(text):
    return ' '.join(str(text).casefold().split())


@dataclass
class Device:
    model: str
    cpu: str
    ram_gb: float
    storage_gb: float
    storage_type: str
    gpu: str
    city: str

    def __post_init__(self):
        for key in ('model', 'cpu', 'gpu', 'city'):
            value = str(getattr(self, key)).strip()
            if not value or len(value) > 200:
                raise ValueError(f"Заполните {key} (до 200 символов)")
            setattr(self, key, value)
        self.ram_gb = number(self.ram_gb, 'RAM', 1, 2048)
        self.storage_gb = number(self.storage_gb, 'Накопитель', 1, 100000)
        if self.storage_type not in ('SSD', 'HDD', 'Mixed'):
            raise ValueError('Тип накопителя: SSD, HDD или Mixed')


@dataclass
class Comparable(Device):
    price: float
    url: str
    observed_at: str
    source: str
    condition: str = 'working_good'
    verified: bool = False

    def __post_init__(self):
        super().__post_init__()
        self.price = number(self.price, 'Цена', 100, 10_000_000)
        try:
            date.fromisoformat(self.observed_at)
        except (TypeError, ValueError):
            raise ValueError('Дата: YYYY-MM-DD') from None
        parsed = urlparse(self.url)
        if parsed.scheme not in ('http', 'https') or not parsed.netloc:
            raise ValueError('Нужна http(s) ссылка на источник')
        if self.source not in ('avito_manual', 'authorized_import', 'demo'):
            raise ValueError('Источник: avito_manual, authorized_import или demo')
        if self.source == 'avito_manual' and not (parsed.hostname == 'avito.ru' or (parsed.hostname or '').endswith('.avito.ru')):
            raise ValueError('Для avito_manual нужна ссылка avito.ru')
        if type(self.verified) is not bool:
            raise ValueError('verified должен быть булевым значением')

    def to_dict(self):
        return asdict(self)
