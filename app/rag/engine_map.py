ENGINE_GROUPS = {
    "ЯМЗ-236М2": "YAMZ_236M2",
    "ЯМЗ-536": "YAMZ_536",
    "ЗМЗ-5234.10": "ZMZ_5234",
    "ЗМЗ-40904.10": "ZMZ_409_COMMON",
    "ЗМЗ-40905.10": "ZMZ_409_COMMON",
}

GROUP_ENGINES = {
    "YAMZ_236M2": ["ЯМЗ-236М2"],
    "YAMZ_536": ["ЯМЗ-536"],
    "ZMZ_5234": ["ЗМЗ-5234.10"],
    "ZMZ_409_COMMON": ["ЗМЗ-40904.10", "ЗМЗ-40905.10"],
}

GROUP_MANUALS = {
    "YAMZ_236M2": ["236-3902150-Б РЭ", "236.01.01 РК"],
    "YAMZ_536": ["536.3902150 РЭ", "536.01.02 РК"],
    "ZMZ_5234": ["Двигатели ЗМЗ-5234.10 со сцеплением. Руководство по ремонту"],
    "ZMZ_409_COMMON": ["Руководство по эксплуатации, ТО и ремонту ЗМЗ-40904.10/40905.10"],
}


def engine_group(engine_model: str) -> str:
    try:
        return ENGINE_GROUPS[engine_model]
    except KeyError as exc:
        raise ValueError(f"Неизвестная модель двигателя: {engine_model}") from exc
