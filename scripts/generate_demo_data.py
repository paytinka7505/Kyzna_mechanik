"""Generate original synthetic fleet data. No customer data is required."""
import json
from pathlib import Path


FAULTS = [
    ("F01", "Клапанный механизм"), ("F02", "Низкое давление масла"),
    ("F03", "Перегрев / охлаждающая жидкость в масле"),
    ("F04", "Ремённый привод"), ("F05", "Генератор"),
    ("F06", "Сцепление"), ("F07", "КПП"),
    ("F08", "Дизельная топливоподача"), ("F09", "Турбокомпрессор / наддув"),
    ("F10", "Компрессор пневмотормозов / насос ГУР"), ("F11", "EGR"),
    ("F12", "Зажигание"), ("F13", "Подача бензина"),
    ("F14", "Цепь ГРМ / гидронатяжитель"),
]


def fleet_specs():
    y236_models = [("МАЗ", "5337"), ("МАЗ", "5551"), ("МАЗ", "54331"),
                   ("Урал", "4320-10"), ("Урал", "5557-10"), ("Урал", "43206")]
    for i in range(13):
        make, model = y236_models[i % len(y236_models)]
        yield make, model, "ЯМЗ-236М2"
    for i in range(12):
        yield "МАЗ", ["5337", "5551", "54331"][i % 3], "ЯМЗ-536"
    for i in range(13):
        yield "ПАЗ", "3205" if i % 2 == 0 else "3206", "ЗМЗ-5234.10"
    for i in range(12):
        yield "УАЗ", "Патриот", "ЗМЗ-40905.10" if i < 8 else "ЗМЗ-40904.10"


def scenario(vehicle_index: int, session_index: int):
    scenarios = [
        {"scenario": "normal"},
        {"scenario": "anomaly", "anomaly_type": "F09", "anomaly_score": 0.88, "confidence": 0.93, "signal_quality": "good"},
        {"scenario": "check_failed"},
        {"scenario": "anomaly", "anomaly_type": "F01", "anomaly_score": 0.72, "confidence": 0.56, "signal_quality": "warning"},
        {"scenario": "anomaly", "anomaly_type": "F07", "anomaly_score": 0.76, "confidence": 0.86, "signal_quality": "good"},
        {"scenario": "anomaly", "anomaly_type": "F11", "anomaly_score": 0.44, "confidence": 0.79, "signal_quality": "good"},
        {"scenario": "anomaly", "anomaly_type": "F02", "anomaly_score": 0.91, "confidence": 0.55, "signal_quality": "good"},
        {"scenario": "normal", "signal_quality": "bad"},
        {"scenario": "anomaly", "anomaly_type": "F14", "anomaly_score": 0.82, "confidence": 0.91, "signal_quality": "good"},
        {"scenario": "anomaly", "anomaly_type": "F10", "anomaly_score": 0.68, "confidence": 0.81, "signal_quality": "bad"},
    ]
    return scenarios[(vehicle_index + session_index) % len(scenarios)]


def main(out_dir: Path | str = "data/demo"):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    vehicles = []
    for i, (make, model, engine) in enumerate(fleet_specs()):
        vehicle_id = f"А{i + 1:03d}АА777"
        sessions = []
        for j in range(3 + i % 3):
            sessions.append({
                "session_id": f"S-{i + 1:02d}-{j + 1:02d}",
                **scenario(i, j),
            })
        vehicles.append({
            "vehicle_id": vehicle_id, "make": make, "model": model,
            "engine_model": engine,
            "fuel": "дизель" if engine.startswith("ЯМЗ") else "бензин",
            "sessions": sessions,
        })
    (out / "vehicles.json").write_text(
        json.dumps({"synthetic": True, "vehicles": vehicles}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (out / "fault_types.json").write_text(
        json.dumps({"fault_types": [{"code": c, "title": t} for c, t in FAULTS]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Generated {len(vehicles)} vehicles in {out}")


if __name__ == "__main__":
    main()
