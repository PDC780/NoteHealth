"""Editable input only: no generated prices, model results or live evidence tokens."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .models import Comparable, number


class DraftDevice(BaseModel):
    model_config = ConfigDict(extra='forbid', str_max_length=200)
    model: str = ''
    cpu: str = ''
    gpu: str = ''
    city: str = ''
    ram_gb: str = ''
    storage_gb: str = ''
    storage_type: Literal['','SSD','HDD','Mixed'] = ''

    @field_validator('ram_gb','storage_gb')
    @classmethod
    def capacity(cls,value,info):
        value=value.strip()
        if value:
            number(value,info.field_name,1,2048 if info.field_name=='ram_gb' else 100000)
        return value


class ValuationDraft(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    format: Literal['notehealth-draft']
    version: Literal[1]
    device: DraftDevice
    battery_wear: float | None = Field(default=None,ge=0,le=100)
    smart_risk: Literal['unknown','ok','warning','critical'] = 'unknown'
    cosmetic: Literal['unknown','good','minor','moderate','severe'] = 'unknown'
    defects: str = Field(default='',max_length=4000)
    without_photos: bool = False
    automatic_market: bool = False
    market_model: str = Field(default='', max_length=200)
    nationwide: bool = False
    comparables: list[dict] = Field(default_factory=list,max_length=1000)

    @field_validator('comparables')
    @classmethod
    def validate_comparables(cls,rows):
        try:
            if any(not isinstance(row.get('url'),str) for row in rows):
                raise ValueError('Ссылка должна быть строкой')
            return [Comparable(**row).to_dict() for row in rows]
        except (ValueError,TypeError) as exc:
            raise ValueError('Некорректный аналог: '+str(exc)) from exc
