LANGUAGE_NAMES = {
    "ru": "русский",
    "en": "English",
    "hi": "हिन्दी",
}

MESSAGES = {
    "llm_key_missing": {
        "ru": "LLM_API_KEY не настроен. Для локальной демонстрации используйте AGENT_MODE=local.",
        "en": "LLM_API_KEY is not configured. Use AGENT_MODE=local for the offline demo.",
        "hi": "LLM_API_KEY कॉन्फ़िगर नहीं है. ऑफ़लाइन डेमो के लिए AGENT_MODE=local उपयोग करें.",
    },
    "llm_unavailable": {
        "ru": "LLM временно недоступна: {error}. Повторите запрос; заявка не отправлялась.",
        "en": "The LLM is temporarily unavailable: {error}. Please retry; no ticket was submitted.",
        "hi": "LLM अस्थायी रूप से उपलब्ध नहीं है: {error}. पुनः प्रयास करें; कोई टिकट नहीं भेजा गया.",
    },
    "no_answer": {
        "ru": "Нет ответа модели.",
        "en": "The model returned no answer.",
        "hi": "मॉडल से कोई उत्तर नहीं मिला.",
    },
    "no_evidence": {
        "ru": "Подтверждённый фрагмент руководства не получен, поэтому технический ответ модели не показан. Уточните вопрос для повторного поиска или выполните дефектовку. Нормативы другого двигателя не применяются.",
        "en": "No verified manual excerpt was retrieved, so the model's technical answer is hidden. Clarify the question to search again or perform a defect inspection. Norms for another engine must not be used.",
        "hi": "मैनुअल का पुष्ट खंड नहीं मिला, इसलिए मॉडल का तकनीकी उत्तर नहीं दिखाया गया है. प्रश्न स्पष्ट करके फिर खोजें या दोष निरीक्षण कराएँ. दूसरे इंजन के मानक लागू नहीं किए जाते.",
    },
    "citation_fallback": {
        "ru": "Ответ модели не прошёл проверку ссылок и скрыт. Проверенные страницы руководства:",
        "en": "The model answer failed citation validation and is hidden. Verified manual pages:",
        "hi": "मॉडल उत्तर स्रोत जाँच में असफल रहा और छिपाया गया है. सत्यापित मैनुअल पृष्ठ:",
    },
    "normal_no_plan": {
        "ru": "В последней записи отклонений не обнаружено. План ремонта не составляется: подтверждённого дефекта нет. Если нужен конкретный технический норматив, задайте вопрос по руководству.",
        "en": "No deviations were found in the latest recording. No repair plan is produced because there is no confirmed defect. Ask a specific manual question if a technical value is needed.",
        "hi": "नवीनतम रिकॉर्डिंग में कोई विचलन नहीं मिला. पुष्ट दोष न होने के कारण मरम्मत योजना नहीं बनाई जाती. तकनीकी मानक चाहिए तो मैनुअल पर स्पष्ट प्रश्न पूछें.",
    },
    "normal_release": {
        "ru": "В последней записи отклонений не обнаружено, поэтому план ремонта не требуется. Это не подтверждает полную исправность автомобиля. Прямого разрешения на перегон или выпуск в найденном руководстве нет; отсутствие запрета не является разрешением. Решение принимает механик/ОТК.",
        "en": "No deviations were found in the latest recording, so no repair plan is needed. This does not prove the vehicle is fully serviceable. The retrieved manual gives no direct permission to drive or release it; absence of a prohibition is not permission. The mechanic/QC team decides.",
        "hi": "नवीनतम रिकॉर्डिंग में कोई विचलन नहीं मिला, इसलिए मरम्मत योजना आवश्यक नहीं है. यह वाहन के पूरी तरह ठीक होने की पुष्टि नहीं है. मिले मैनुअल में चलाने या रवाना करने की सीधी अनुमति नहीं है; निषेध का अभाव अनुमति नहीं है. निर्णय मैकेनिक/OTK लेता है.",
    },
    "invalid_citations": {
        "ru": "Ответ модели не прошёл проверку ссылок, поэтому не показан. Повторите вопрос или используйте найденные источники:\n",
        "en": "The model's answer failed citation validation and is hidden. Ask again or use the retrieved sources:\n",
        "hi": "मॉडल का उत्तर स्रोत जाँच में असफल रहा, इसलिए उसे छिपाया गया है. फिर पूछें या मिले स्रोत देखें:\n",
    },
    "unverified_number": {
        "ru": "В ответе обнаружено неподтверждённое число. Текст скрыт. Проверенные источники:\n",
        "en": "The answer contains an unverified number and is hidden. Verified sources:\n",
        "hi": "उत्तर में अपुष्ट संख्या मिली, इसलिए उसे छिपाया गया है. पुष्ट स्रोत:\n",
    },
    "limited": {
        "ru": "Превышен безопасный лимит шагов агента. Уточните команду; автоматическая отправка заявки не выполнялась.",
        "en": "The agent exceeded its safe step limit. Clarify the request; no ticket was submitted automatically.",
        "hi": "एजेंट की सुरक्षित चरण-सीमा पार हो गई. अनुरोध स्पष्ट करें; कोई टिकट स्वतः नहीं भेजा गया.",
    },
    "recording_failed": {
        "en": "The recording is unusable. Engine condition was NOT assessed. Repeat the measurement without background noise. Diagnosis and ticket creation are blocked.",
        "hi": "रिकॉर्डिंग उपयोग योग्य नहीं है. इंजन की स्थिति का आकलन नहीं किया गया. बिना बाहरी शोर के फिर मापें. निदान और टिकट निषिद्ध हैं.",
    },
    "data_inconsistent": {
        "en": "The service returned inconsistent data. Engine condition was not assessed; repeat the request.",
        "hi": "सेवा ने असंगत डेटा लौटाया. स्थिति का आकलन नहीं हुआ; अनुरोध दोहराएँ.",
    },
    "model_mismatch": {
        "en": "The reported fault type is incompatible with this engine. Do not apply another engine's norms. Recheck the source data or inspect the engine; no ticket was created.",
        "hi": "बताया गया दोष इस इंजन के अनुकूल नहीं है. दूसरे इंजन के मानक न लगाएँ. डेटा जाँचें या निरीक्षण करें; टिकट नहीं बना.",
    },
    "insufficient_confidence": {
        "en": "The model did not establish a fault confidently. Make a new recording. No ticket can be created before confirming the diagnosis.",
        "hi": "मॉडल दोष की पुष्टि नहीं कर सका. नई रिकॉर्डिंग करें. निदान की पुष्टि से पहले टिकट नहीं बनेगा.",
    },
}


def message(key: str, language: str, **kwargs) -> str:
    values = MESSAGES[key]
    template = values.get(language) or values.get("en") or values["ru"]
    return template.format(**kwargs)


def safe_diagnosis_text(data: dict, language: str) -> str:
    if language == "ru":
        from app.agent.local import LocalAgent
        return LocalAgent.diagnosis_text(data)
    state = data["decision"]["state"]
    if state == "RECORDING_FAILED":
        key = "recording_failed"
    elif state == "DATA_INCONSISTENT":
        key = "data_inconsistent"
    elif state == "MODEL_DATA_MISMATCH":
        key = "model_mismatch"
    else:
        key = "insufficient_confidence"
    return message(key, language)
