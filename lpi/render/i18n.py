"""Multilingual label heading dictionaries for English, Hindi, and Telugu."""

from __future__ import annotations

from lpi.schemas.common import LangMode

TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {
        "nutrition_title": "NUTRITIONAL INFORMATION (Approx.)",
        "per_100g": "Per 100 g",
        "per_100ml": "Per 100 ml",
        "per_serve": "Per Serve",
        "rda_pct": "% RDA*",
        "energy": "Energy",
        "protein": "Protein",
        "carbs": "Carbohydrate",
        "total_sugars": "of which Total Sugars",
        "added_sugars": "Added Sugars",
        "total_fat": "Total Fat",
        "sat_fat": "Saturated Fat",
        "trans_fat": "Trans Fat",
        "cholesterol": "Cholesterol",
        "sodium": "Sodium",
        "ingredients": "Ingredients",
        "allergens": "Allergen Advice",
        "mrp": "MRP (Incl. of all taxes)",
        "net_qty": "Net Qty",
        "serving_size": "Serving Size",
        "mfd": "Mfd.",
        "best_before": "Best Before",
        "batch": "Batch No.",
        "mkt_by": "Mfd. & Mkt. By",
        "care": "Customer Care",
    },
    "hi": {
        "nutrition_title": "पोषण संबंधी जानकारी (लगभग)",
        "per_100g": "प्रति 100 ग्राम",
        "per_100ml": "प्रति 100 मिली",
        "per_serve": "प्रति सर्विंग",
        "rda_pct": "% आरडीए*",
        "energy": "ऊर्जा",
        "protein": "प्रोटीन",
        "carbs": "कार्बोहाइड्रेट",
        "total_sugars": "कुल चीनी",
        "added_sugars": "अतिरिक्त चीनी",
        "total_fat": "कुल वसा",
        "sat_fat": "संतृप्त वसा",
        "trans_fat": "ट्रांस वसा",
        "cholesterol": "कोलेस्ट्रॉल",
        "sodium": "सोडियम",
        "ingredients": "सामग्री",
        "allergens": "एलर्जी चेतावनी",
        "mrp": "अधिकतम खुदरा मूल्य (सभी कर सहित)",
        "net_qty": "शुद्ध मात्रा",
        "serving_size": "सर्विंग आकार",
        "mfd": "निर्माण तिथि",
        "best_before": "सर्वोत्तम उपयोग",
        "batch": "बैच क्र.",
        "mkt_by": "निर्माता",
        "care": "ग्राहक सेवा",
    },
    "te": {
        "nutrition_title": "పోషకాహార సమాచారం (సుమారు)",
        "per_100g": "100 గ్రాములకు",
        "per_100ml": "100 మి.లీ.కు",
        "per_serve": "ప్రతి సర్వింగ్",
        "rda_pct": "% ఆర్డీఏ*",
        "energy": "శక్తి",
        "protein": "ప్రోటీన్",
        "carbs": "పిండి పదార్థాలు",
        "total_sugars": "మొత్తం చక్కెర",
        "added_sugars": "చేర్చిన చక్కెర",
        "total_fat": "మొత్తం కొవ్వు",
        "sat_fat": "సంతృప్త కొవ్వు",
        "trans_fat": "ట్రాన్స్ కొవ్వు",
        "cholesterol": "కొలెస్ట్రాల్",
        "sodium": "సోడియం",
        "ingredients": "పదార్థాలు",
        "allergens": "అలెర్జీ సూచన",
        "mrp": "గరిష్ట చిల్లర ధర (అన్ని పన్నులతో)",
        "net_qty": "నికర పరిమాణం",
        "serving_size": "సర్వింగ్ పరిమాణం",
        "mfd": "తయారీ తేదీ",
        "best_before": "ఉత్తమ వినియోగం",
        "batch": "బ్యాచ్ నం.",
        "mkt_by": "తయారీదారు",
        "care": "కస్టమర్ కేర్",
    },
}


def get_label_strings(lang_mode: LangMode) -> dict[str, str]:
    """Return bilingual or monolingual label UI strings for the requested LangMode."""
    en = TRANSLATIONS["en"]
    if lang_mode == LangMode.EN:
        return dict(en)
    if lang_mode == LangMode.HI:
        return dict(TRANSLATIONS["hi"])
    if lang_mode == LangMode.TE:
        return dict(TRANSLATIONS["te"])
    sec = TRANSLATIONS["hi"] if lang_mode == LangMode.EN_HI else TRANSLATIONS["te"]
    return {key: f"{en[key]} / {sec[key]}" for key in en}
