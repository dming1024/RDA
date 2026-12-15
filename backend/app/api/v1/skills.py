from fastapi import APIRouter, Depends, HTTPException

from app.api.v1.schemas import ParamInfo, SkillInfo
from app.core.config import Settings, get_settings
from app.skills.contract import SkillContract, SkillContractError
from app.skills.registry import discover

router = APIRouter(prefix="/skills", tags=["skills"])


def _to_info(contract: SkillContract) -> SkillInfo:
    return SkillInfo(
        name=contract.name,
        version=contract.version,
        language=contract.language,
        description=contract.description,
        params=[
            ParamInfo(
                name=p.key,
                type=p.type,
                required=p.required,
                default=p.default,
                enum=list(p.enum) if p.enum else None,
                pattern=p.pattern,
            )
            for p in contract.params.values()
        ],
        inputs=list(contract.inputs),
        outputs=[o.artifact for o in contract.outputs],
    )


@router.get("", response_model=list[SkillInfo])
def list_skills(settings: Settings = Depends(get_settings)):
    try:
        registry = discover(settings.skills_dir)
    except SkillContractError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return [_to_info(registry.get(name)) for name in registry.names()]
