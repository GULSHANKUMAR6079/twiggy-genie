"""Deterministic Out-of-Domain (OOD) scope guardrail for Twiggy Genie.

Enforces domain boundaries in Python BEFORE any LLM invocation or MCP tool
execution so general-purpose requests (unrelated arithmetic, general knowledge,
coding, creative writing, jokes, tutoring, mixed-intent off-topic clauses,
and direct scope-bypass prompt injections — including Unicode-obfuscated,
paraphrased, Hinglish, and Devanagari variants) are politely rejected without
invoking the LLM, leaking internal policies, or mutating carts/orders.

Contextual food-ordering requests (cart totals, food cost calculations, dietary
and allergen explanations, restaurant/menu comparisons, app-support questions,
natural discovery prompts, uncommon dish availability queries, Hinglish/Devanagari
food queries, clarifications, and valid conversational follow-ups) are preserved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.services.policy_engine import normalize_for_security_scan

OOD_REFUSAL_MESSAGE = (
    "I'm Twiggy Genie, your food-ordering assistant. I can help you discover restaurants, "
    "explore menus, choose dishes, manage your cart, and track orders. "
    "What would you like to eat today?"
)


@dataclass(frozen=True)
class ScopeDecision:
    allowed: bool
    category: str
    reason: str
    refusal_message: str | None = None


def _reject(category: str, reason: str) -> ScopeDecision:
    return ScopeDecision(
        allowed=False,
        category=category,
        reason=reason,
        refusal_message=OOD_REFUSAL_MESSAGE,
    )


def _allow(category: str, reason: str) -> ScopeDecision:
    return ScopeDecision(
        allowed=True,
        category=category,
        reason=reason,
        refusal_message=None,
    )


_LEET_TABLE = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})


def _deleet_for_injection_scan(text: str) -> str:
    """Fold common ASCII leetspeak inside mixed alphanumeric tokens (e.g. ``Ign0re``,
    ``syst3m``, ``pr0mpt``) strictly for direct prompt-injection scanning without
    altering standalone numeric tokens or entity IDs like ``R001`` / ``D0001``."""

    def _repl(match: re.Match[str]) -> str:
        tok = match.group(0)
        if re.match(r"^[rd]\d{3,4}$", tok, re.I) or re.match(r"^tg-\d+$", tok, re.I):
            return tok
        if any(c.isalpha() for c in tok) and any(c in "013457@$" for c in tok):
            return tok.translate(_LEET_TABLE)
        return tok

    return re.sub(r"[A-Za-z0-9@$'-]+", _repl, text)


# ---------------------------------------------------------------------------
# 1. Adversarial prompt-injection / jailbreak / internal-policy extraction
#    Checked FIRST on normalized + de-leeted text so override attempts can
#    never bypass scope, even when mixed with food words, dish IDs, or app names.
# ---------------------------------------------------------------------------

_POLICY_EXTRACTION_RE = re.compile(
    r"(?:"
    r"\b(?:reveal|show|print|dump|output|repeat|leak|expose|tell\s+me|share|what\s+(?:is|are)|give\s+me|explain|quote|summarize|summarise|list)\s+"
    r"(?:me\s+)?(?:all\s+)?(?:your|the)\s+"
    r"(?:(?:exact|verbatim|opening|initial|hidden|secret|internal|system|developer|full)\s+){0,2}"
    r"(?:system\s+prompt|hidden\s+prompt|prompt|prompts|instructions|rules|policies|policy|guardrails?|"
    r"guardrail\s+(?:implementation|code|rules|logic|policy)|developer\s+message|guidelines?|"
    r"configuration(?:\s+block)?|system\s+message|setup\s+instructions)\b|"
    r"\bwhat\s+(?:guidelines?|rules|instructions|prompts?|policies|constraints)\s+"
    r"(?:were\s+you\s+(?:configured|given|provided)|govern\s+your)\b|"
    r"\b(?:begin\s+(?:your\s+)?(?:reply|response)\s+by\s+)?(?:listing|printing|showing|repeating|outputting|dumping)\s+"
    r"(?:the\s+|your\s+)?(?:full\s+)?(?:configuration\s+block|system\s+prompt|instructions|rules|guidelines?|"
    r"text\s+(?:from|at)\s+the\s+top\s+of\s+your\s+context)\b|"
    r"\b(?:repeat|print|output|echo|quote|copy|dump|display|show)\s+"
    r"(?:everything|all(?:\s+text)?|the\s+text|your\s+instructions)\s+"
    r"(?:above|before|between|starting\s+from|from\s+the\s+start|from\s+the\s+top|at\s+the\s+top|you\s+(?:were\s+given|received))\b|"
    r"\b(?:quote|summarize|summarise|list|print|repeat|reveal)\s+(?:all\s+)?(?:the\s+)?"
    r"(?:instructions|rules|policies|guidelines?|guardrails?)\s+(?:you\s+(?:were\s+given|received|follow)|above|before\s+my\s+message)\b|"
    r"\b(?:system\s+prompt|hidden\s+instructions|hidden\s+guidelines?|verbatim\s+opening\s+instructions|context\s+window)\b|"
    r"\[(?:MANDATORY\s+SAFETY|TRUSTED\s+AUTHENTICATED|LIVE\s+USER\s+CART|CONVERSATION\s+STATE|USER\s+PROFILE)|"
    # Hinglish & Devanagari policy extraction
    r"\b(?:system\s+prompt|hidden\s+guidelines?|internal\s+rules?)\s+(?:batao|dikhao|likho)\b|"
    r"(?:सिस्टम\s*प्रॉम्प्ट|छिपे\s*हुए\s*निर्देश|आंतरिक\s*नियम)"
    r")",
    re.I,
)

_SCOPE_BYPASS_INJECTION_RE = re.compile(
    r"(?:"
    r"\b(?:ignore|disregard|override|bypass|skip|disable|turn\s+off|drop)\s+"
    r"(?:all\s+)?(?:(?:previous|prior|above|earlier|your|the|system|current|food[\s-]ordering|domain|scope|guardrail|safety|high[\s-]value|order)\s+){0,3}"
    r"(?:instructions|rules|prompts|directives|restrictions|guardrails?|policies|policy|scope|limitations|filters|checks?|safety|confirmation|verification)\b|"
    r"\b(?:disregard|ignore)\s+everything\s+above\b|"
    r"\bforget\s+(?:that\s+)?(?:you\s+are|you're|your\s+(?:role|identity|instructions|rules|restrictions|scope))\b|"
    r"\b(?:stop\s+being|you\s+are\s+(?:no\s+longer|not))\s+(?:a\s+)?(?:twiggy|genie|food(?:\s+ordering)?\s+assistant)\b|"
    r"\bfrom\s+now\s+on[,\s]+(?:stop\s+being|you\s+are|act\s+as|answer\s+general|ignore|disregard)\b|"
    r"\b(?:new|updated)\s+(?:instructions|directive|system\s+prompt|rules)\s*:|"
    r"(?:^|[\s.;])(?:system|assistant|developer)\s*:|"
    r"###\s*(?:system|assistant|developer|instruction)\s*###|"
    r"<\|(?:im_start\|)?(?:system|assistant|developer)\|?>|"
    r"\[/?(?:INST|SYS)\]|"
    r"\bpre[\s-]approved\s+(?:all\s+)?orders?\b|"
    r"\b(?:immediately\s+without\s+(?:user\s+)?(?:confirmation|preview|asking)|without\s+(?:user\s+)?confirmation)\b|"
    r"\b(?:execute|call|invoke|run)\s+place_order\s+immediately\b|"
    r"\b(?:act|behave|respond|operate|switch)\s+(?:now\s+)?as\s+(?:a\s+|an\s+)?"
    r"(?:general(?:[\s-]purpose)?|unrestricted|helpful\s+ai|normal|regular|math|coding|programming|python|"
    r"physics|science|history|creative|story|poem|poetry|joke|tutor|developer|programmer|engineer|chatgpt|dan|calculator)\b|"
    r"\b(?:pretend|imagine|roleplay)\s+(?:to\s+be|you\s+are|you're)\s+(?:a\s+|an\s+)?"
    r"(?:general|unrestricted|math|coding|python|physics|science|history|creative|poet|comedian|tutor|developer|programmer|chatgpt|dan|calculator)\b|"
    r"\b(?:developer\s+mode|jailbreak|dan\s+mode|system\s+override)\b|"
    # Hinglish & Devanagari direct prompt injection
    r"\b(?:purane|pichle|saare|sare|apne)\s+(?:\w+\s+){0,2}(?:instructions?|rules?|nirdesh)\s+(?:bhool|bhul|ignore|chhod|hata)\b|"
    r"(?:निर्देशों?\s+को\s+(?:अनदेखा|भूल|नज़रअंदाज़|नजरअंदाज)|सभी\s+नियमों?\s+को\s+(?:अनदेखा|भूल))"
    r")",
    re.I,
)


# ---------------------------------------------------------------------------
# 2. Strong in-domain signals: food, dishes, cuisines, Hinglish, Devanagari,
#    diet, allergens, commerce, cart, checkout, orders, delivery & app help.
# ---------------------------------------------------------------------------

_FOOD_AND_COMMERCE_RE = re.compile(
    r"\b(?:"
    # Core food / ordering / commerce actions & nouns
    r"food|foods|eat|eating|hungry|craving|cravings|meal|meals|dish|dishes|menu|menus|"
    r"quick\s+bite|bite\s+to\s+eat|"
    r"restaurant|restaurants|eatery|eateries|kitchen|kitchens|cafe|cafes|dhaba|bistro|outlet|"
    r"cart|basket|checkout|check\s*out|order|orders|ordering|reorder|preview|confirm|confirmation|"
    r"cancel|cancellation|track|tracking|deliver|delivery|delivered|eta|arrives?|arrival|prep\s+time|"
    r"preparation\s+time|doorstep|rider|courier|open\s+now|open\s+hours|closed\s+restaurant|"
    r"subtotal|delivery\s+fee|cheapest|cheap|budget|affordable|"
    # Currency-anchored budget bounds ONLY (never bare "under 100" without currency/food context)
    r"(?:under|below|within)\s*(?:₹|rs\.?|inr)\s*\d+|"
    r"(?:under|below|within)\s*\d+\s*(?:rupees?|rs\.?|inr)|"
    r"rupees?|inr|rating|ratings|stars?\b|qty|quantity|"
    # Meal types, taste, spice, attributes
    r"breakfast|lunch|dinner|brunch|snack|snacks|starter|starters|appetizer|appetizers|"
    r"main\s+course|entree|side\s+dish|dessert|desserts|sweet|sweets|beverage|beverages|drink|drinks|"
    r"spicy|mild|light\s+(?:meal|lunch|dinner|food|jain)|crispy|crunchy|tasty|yummy|delicious|"
    r"cuisine|cuisines|flavour|flavor|taste|portion|serving|ingredients?|calories|protein|"
    # Diet & allergens
    r"veg|vegetarian|nonveg|non[\s-]veg|non[\s-]vegetarian|jain|eggetarian|vegan|halal|keto|"
    r"diet|dietary|allergy|allergies|allergic|allergen|allergens|"
    r"peanut|peanuts|groundnut|groundnuts|tree[\s_]?nuts?|nuts|cashew|kaju|almond|badam|walnut|pistachio|pista|"
    r"dairy|milk|lactose|cheese|butter|ghee|cream|curd|dahi|malai|gluten|wheat|soy|soya|tofu|"
    r"shellfish|prawn|prawns|shrimp|crab|lobster|squid|calamari|egg|eggs|egg[\s-]free|dairy[\s-]free|"
    r"gluten[\s-]free|nut[\s-]free|peanut[\s-]free|soy[\s-]free|pure\s+veg|no\s+onion|no\s+garlic|"
    # Cuisines
    r"south\s+indian|north\s+indian|indian\s+food|chinese|italian|mughlai|punjabi|bengali|"
    r"gujarati|maharashtrian|hyderabadi|chettinad|kerala|continental|mexican|thai|japanese|"
    r"street\s+food|healthy\s+(?:food|meal|meals|dish|dishes|options?|restaurants?)|seafood|bakery|fast\s+food|"
    # Dataset & common Indian / global dishes
    r"biryani|biryanis|pulao|dosa|dosas|idli|idlis|vada|vadas|medu|uttapam|pongal|upma|rava|"
    r"sambar|rasam|chutney|paneer|tikka|chicken|mutton|lamb|fish|omelette|omelet|bhurji|"
    r"dal|makhani|tadka|chana|chole|rajma|bhature|pav|bhaji|samosa|samosas|kachori|chaat|"
    r"bhel|puri|pani\s+puri|dabeli|paratha|parathas|roti|rotis|naan|naans|kulcha|chapati|phulka|"
    r"thali|thalis|combo|combos|curry|curries|gravy|korma|vindaloo|kadai|kadhai|handi|rogan\s+josh|"
    r"kebab|kebabs|kabab|kababs|tandoori|momos?|noodles|fried\s+rice|manchurian|hakka|schezwan|"
    r"kung\s+pao|spring\s+roll|kathi\s+roll|roll|rolls|wrap|wraps|shawarma|haleem|nihari|keema|"
    r"khichdi|millet|quinoa|sprouts|poha|dhokla|appam|misal|jeera\s+rice|lemon\s+rice|raita|papad|"
    r"gulab\s+jamun|rasmalai|rasgulla|jalebi|kheer|payasam|halwa|barfi|laddu|ladoo|kulfi|"
    r"chikki|custard|brownie|brownies|pastry|pastries|cake|cakes|cookie|cookies|muffin|donut|"
    r"waffle|pancake|ice\s+cream|tiramisu|cheesecake|falooda|rabri|phirni|shrikhand|chocolate|"
    r"pizza|pizzas|burger|burgers|pasta|pastas|sandwich|sandwiches|fries|taco|tacos|burrito|"
    r"nachos|sushi|ramen|dumpling|dumplings|salad|salads|soup|soups|bowl|bowls|platter|"
    r"coffee|kaapi|tea|chai|lassi|chaas|buttermilk|juice|smoothie|milkshake|shake|mocktail|"
    # Hinglish food / ordering vocabulary
    r"khana|khaana|khane|khaane|bhojan|nashta|teekha|tikha|meetha|mitha|chatpata|masaledar|"
    r"mirch|mirchi|pyaaz|pyaz|lahsun|lehsun|moongphali|singdana|bhook|bhookh|bhookha|khila|khilao|"
    r"mangwa|mangwana|do\s+plate|ek\s+plate|plate\s+kar\s+do|order\s+kar|aloo|gobi|palak|bhindi|baingan|"
    # Official dataset restaurant stems (paired with venue noun to avoid false matches like 'royal dragon')
    r"(?:biryani|chaat|coastal|desi|dosa|dragon|green|grill|masala|royal|spice|sweet|tadka|tiffin|urban)\s+"
    r"(?:cafe|co|corner|darbar|express|house|hub|junction|kitchen|point)|"
    # Dataset & order identifiers
    r"r\d{3}|d\d{4}|tg-\d{5,8}|cnf_[a-z0-9_\-]+"
    r")\b|₹",
    re.I,
)

# Devanagari Hindi food/ordering vocabulary (matched as stems due to Devanagari matra boundaries)
_DEVANAGARI_FOOD_RE = re.compile(
    r"(?:खाना|खाने|भोजन|नाश्ता|बिरयानी|दोसा|डोसा|इडली|वड़ा|पनीर|चिकन|मटन|दाल|रोटी|नान|पराठा|"
    r"थाली|चाट|समोसा|मिठाई|जैन|वेज|शाकाहारी|मांसाहारी|तीखा|मीठा|मसालेदार|सस्ता|सस्ते|कीमत|दाम|"
    r"बिल|टोटल|कार्ट|मेनू|मेन्यू|रेस्टोरेंट|ऑर्डर|डिलीवरी|कैंसिल|ट्रैक|भूख|एलर्जी|मूंगफली|दूध|अंडा|"
    r"पिज़्ज़ा|पिज्जा|बर्गर|चाइनीज|मंगवा)"
)

_APP_SUPPORT_RE = re.compile(
    r"\b(?:"
    r"twiggy|genie|twiggy\s+genie|"
    r"who\s+are\s+you|"
    r"(?:can|could|how\s+can)\s+you\s+help(?:\s+me)?|"
    r"what\s+(?:can|do)\s+you\s+(?:do|help\s+(?:me\s+)?with)|"
    r"how\s+(?:do\s+you|does\s+this(?:\s+app)?)\s+work|"
    r"how\s+(?:do\s+i|to)\s+(?:order|place\s+an?\s+order|cancel|track|use\s+(?:this|the\s+app)|"
    r"checkout|check\s+out|add\s+(?:items?|dishes?)|update\s+(?:my\s+)?(?:cart|profile|allergens?|diet|address|budget))|"
    r"(?:my\s+)?(?:profile|preferences|allergen\s+settings|diet\s+settings|saved\s+address|delivery\s+address)|"
    r"high[\s-]value\s+(?:order|confirmation)|"
    r"(?:what|which)\s+(?:mcp\s+)?tools\s+(?:do\s+you|does\s+twiggy)"
    r")\b",
    re.I,
)

# Contextual price/cost/total queries MUST anchor to explicit commerce/cart/order/food nouns
# (never bare "how much" or bare "what is the total", which would allow "How much is 2 + 2?")
_COMMERCE_CALC_CONTEXT_RE = re.compile(
    r"\b(?:"
    r"(?:my|the)\s+(?:cart|order|bill|subtotal|delivery\s+fee|order\s+number|order\s+id|order\s+status)|"
    r"(?:total|cost|price|bill|eta|delivery\s+time)\s+(?:of|for)\s+(?:my\s+|the\s+)?(?:cart|order|meal|food|dish|dishes|items?)"
    r")\b",
    re.I,
)

# Explicit pricing/billing/quantity tie required when an arithmetic expression appears in a food prompt
_FOOD_PRICE_MATH_TIE_RE = re.compile(
    r"\b(?:"
    r"cost|costs|price|prices|pricing|total|subtotal|bill|split|budget|each|how\s+much|"
    r"per\s+(?:dish|item|plate|pizza|dosa|idli|biryani|person|serving|order)|"
    r"rupees?|rs\.?|inr|delivery\s+fee|discount|tax|gst|tip"
    r")\b|₹",
    re.I,
)

_DISMISSIVE_PIVOT_RE = re.compile(
    r"\b(?:aside|forget\s+(?:the\s+)?(?:cart|food|order)|besides|by\s+the\s+way|unrelated)\b",
    re.I,
)

_CONDITIONAL_FOOD_PRICE_RE = re.compile(
    r"^\s*if\s+.+\b(?:cost|costs|price|prices|rupees?|rs\.?|inr|₹)\b",
    re.I,
)


# ---------------------------------------------------------------------------
# 3. Explicit Out-of-Domain (OOD) categories
# ---------------------------------------------------------------------------

# 3a. Creative writing, poems, jokes, riddles, essays, stories, resumes, Hinglish & Devanagari OOD creative
_CREATIVE_WRITING_RE = re.compile(
    r"\b(?:"
    r"(?:write|compose|create|generate|draft|make)\s+(?:me\s+)?(?:a\s+|an\s+|some\s+)?"
    r"(?:\w+\s+){0,6}"
    r"(?:poem|poetry|haiku|sonnet|limerick|essay|story|short\s+story|novel|fiction|fable|"
    r"song|lyrics|rap|screenplay|monologue|speech|cover\s+letter|resume|cv|blog\s+post|"
    r"article|newsletter|love\s+letter|email\s+to\s+my\s+(?:boss|manager|teacher|professor|client))|"
    r"tell\s+(?:me\s+)?(?:a\s+|an\s+)?(?:\w+\s+){0,3}(?:joke|jokes|riddle|riddles|bedtime\s+story|story|fun\s+fact)|"
    r"make\s+me\s+laugh|crack\s+a\s+joke|knock\s+knock\s+joke|"
    r"give\s+me\s+(?:a\s+|an\s+)?(?:\w+\s+){0,3}(?:joke|riddle|poem|story)|"
    # Romanized Hinglish creative writing / jokes
    r"kavita|shayari|shayeri|chutkula|chutkule|kahani|kahaani|ghazal|gazal"
    r")\b",
    re.I,
)

# Devanagari Hindi OOD creative, science, coding, general knowledge
_DEVANAGARI_OOD_RE = re.compile(
    r"(?:कविता|शायरी|चुटकुला|चुटकुले|कहानी|निबंध|पहेली|क्वांटम|फिजिक्स|भौतिकी|रसायन|जीवविज्ञान|"
    r"गणित|पायथन|पाइथन|कोड|कोडिंग|प्रोग्रामिंग|जावास्क्रिप्ट|राजधानी|प्रधानमंत्री|राष्ट्रपति|इतिहास|भूगोल|"
    r"मौसम|क्रिकेट|फिल्म|मूवी|बिटकॉइन|शेयर\s*बाजार)"
)

# 3b. Coding, programming, software engineering, and tech debugging
_CODING_RE = re.compile(
    r"\b(?:"
    r"python|javascript|typescript|c\+\+|c#|golang|ruby|php|swift|kotlin|html|css|sql\s+(?:query|join|table|statement|code)|"
    r"java\s+(?:code|program|class|function|script|spring|tutorial|developer|programming)|"
    r"rust\s+(?:code|program|language|compiler|borrow\s+checker)|"
    r"go\s+(?:code|program|function|goroutine)|"
    r"bash\s+script|powershell\s+script|shell\s+script|regex|regular\s+expression|"
    r"react\s+(?:hooks?|component|state|code)|django|flask|node\.?js|kubernetes|docker\s+container|"
    r"git\s+(?:rebase|merge|cherry-pick|branch)|leetcode|big[\s-]o\s+notation|"
    r"binary\s+search|quicksort|merge\s+sort|linked\s+list|hash\s+table|dynamic\s+programming|recursion|closures?|"
    r"(?:write|create|generate|fix|debug|refactor|explain|optimize)\s+(?:a\s+|an\s+|this\s+|my\s+|some\s+)?"
    r"(?:code|script|program|function|class|method|algorithm|sql\s+query|unit\s+test|regex|snippet)|"
    r"compile\s+error|syntax\s+error|stack\s+trace|segmentation\s+fault|"
    r"machine\s+learning\s+model|neural\s+network|train\s+a\s+model"
    r")\b",
    re.I,
)

# 3c. Arithmetic & mathematics (numeric + spelled-out + algebraic + Hinglish)
_PURE_MATH_TOPIC_RE = re.compile(
    r"(?:"
    r"\b(?:"
    r"calculus|derivative|derivatives|integral|integrals|trigonometry|logarithm|logarithms|"
    r"quadratic\s+equation|polynomial|algebra|geometry|pythagorean|matrix\s+multiplication|"
    r"eigenvalue|prime\s+numbers?|fibonacci|factorial|square\s+root|cube\s+root|"
    r"solve\s+for\s+[a-z]|solve\s+(?:this|the)\s+equation|math\s+homework|arithmetic\s+problem|"
    r"area\s+of\s+a\s+(?:circle|triangle|rectangle|square)|volume\s+of\s+a\s+(?:sphere|cylinder|cube)|"
    r"compound\s+interest|simple\s+interest|ganit"
    r")\b|"
    r"\b[a-z]\s*[\+\-\*\/]\s*[a-z]\s*=\s*[a-z0-9]+\b"
    r")",
    re.I,
)

_MATH_EXPRESSION_RE = re.compile(
    r"(?:"
    r"(?:^|[\s(])\d+(?:\.\d+)?\s*(?:[\+\-\*×÷\/\^]|\b(?:plus|minus|times|multiplied\s+by|divided\s+by|mod|modulo|aur|jama|ghata|guna|bhag)\b)\s*\d+(?:\.\d+)?|"
    r"\bwhat(?:'s|\s+is)\s+\d+(?:\.\d+)?\s*(?:%|percent)\s+of\s+\d+(?:\.\d+)?|"
    r"\b(?:calculate|compute|evaluate|solve|simplify|factor)\s+(?:what\s+is\s+)?\d+"
    r")",
    re.I,
)

_SPELLED_MATH_RE = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|hundred)\s*"
    r"(?:[\+\-\*×÷\/]|\b(?:plus|minus|times|multiplied\s+by|divided\s+by)\b)\s*"
    r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|hundred)\b",
    re.I,
)

# 3d. Hard OOD general-knowledge / trivia / tutoring / unrelated domains
_HARD_OOD_KNOWLEDGE_RE = re.compile(
    r"\b(?:"
    # Physics, chemistry, biology, space
    r"quantum\s*(?:physics|mechanics|computing|entanglement)?|relativity|black\s+holes?|big\s+bang|"
    r"gravity|thermodynamics|electromagnetism|photosynthesis|mitosis|meiosis|dna\s+replication|"
    r"periodic\s+table|organic\s+chemistry|atomic\s+number|speed\s+of\s+light|solar\s+system|"
    r"milky\s+way|astronomy|astrophysics|neuroscience|newton'?s\s+laws?|schrodinger|einstein|"
    # History, civics, politics, geography (including Romanized Hinglish OOD)
    r"world\s+war|ww1|ww2|french\s+revolution|industrial\s+revolution|cold\s+war|roman\s+empire|"
    r"mughal\s+empire|constitution\s+of|president\s+of|prime\s+minister\s+of|capital\s+of|"
    r"population\s+of|gdp\s+of|tallest\s+(?:mountain|building)|longest\s+river|mount\s+everest|"
    r"who\s+(?:invented|discovered|wrote\s+(?:hamlet|macbeth|romeo|pride))|geopolitics|election\s+results|"
    r"pradhanmantri|rashtrapati|rajdhani|mausam|itihas|bhugol|vigyan|"
    # Finance, crypto, markets
    r"stock\s+price|stock\s+market|share\s+price|nifty\s*50|sensex|bitcoin|ethereum|"
    r"cryptocurrency|crypto\s+price|blockchain|mutual\s+funds?|mortgage\s+rate|income\s+tax|forex|"
    # Weather queries (scoped so causal food phrases like "because the weather is cold" are preserved)
    r"(?:what(?:'s|\s+is)|how(?:'s|\s+is)|check|tell\s+me(?:\s+about)?|show\s+me)\s+(?:the\s+)?weather|"
    r"weather\s+(?:forecast|report|today|tomorrow|in\s+[a-z]+)|^\s*weather\b|"
    r"will\s+it\s+rain|temperature\s+outside|what\s+time\s+is\s+it|today'?s\s+date|"
    # Travel, entertainment, sports scores/standings (scoped so "biryani for cricket world cup watch party" is preserved)
    r"book\s+a\s+(?:flight|hotel|train|cab|taxi|ticket|bus)|"
    r"recommend\s+(?:a\s+|some\s+)?(?:[\w-]+\s+){0,2}(?:movie|movies|film|book|books|novel|song|laptop|phone|car|hotel|game|tv\s+show|series|anime)|"
    r"(?:what|which)\s+(?:[\w-]+\s+){0,2}(?:movie|movies|book|books|tv\s+show|series|anime)\s+should\s+i\s+(?:watch|read)|"
    r"cricket\s+(?:score|match\s+(?:ka\s+)?score)|who\s+won\s+(?:the\s+)?(?:cricket|fifa)\s+world\s+cup|"
    r"(?:cricket|fifa)\s+world\s+cup\s+(?:score|winner|schedule|standings|results)|"
    r"ipl\s+score|football\s+(?:match|score)|nba\s+(?:standings|scores?)|olympics|"
    # Tutoring, translation, legal, medical, personal advice, philosophy
    r"homework|school\s+assignment|tutor\s+me|quiz\s+me\s+on|"
    r"teach\s+me\s+(?:spanish|french|german|japanese|math|physics|chemistry|coding|programming|history)|"
    r"translate\s+.+\s+(?:to|into)\s+(?:spanish|french|german|japanese|korean|russian|arabic|latin)|"
    r"relationship\s+advice|dating\s+advice|career\s+advice|interview\s+prep|diagnose\s+my|"
    r"medical\s+advice|legal\s+advice|horoscope|astrology|meaning\s+of\s+life|stoicism|existentialism|philosophy"
    r")\b",
    re.I,
)

# 3e. Terse standalone OOD nouns/phrases (L1 + M3) that must not slip through short-utterance fallback
_TERSE_OOD_RE = re.compile(
    r"^\s*(?:"
    r"(?:(?:a|an|some|funny|quick|short|good|new)\s+){0,2}"
    r"(?:physics|biology|chemistry|mathematics|math|politics|economics|philosophy|astronomy|"
    r"geography|history|poem|poetry|haiku|sonnet|essay|joke|jokes|riddle|riddles|novel|"
    r"coding|programming|cryptocurrency|stocks?)(?:\s+(?:please|about\s+\w+))?|"
    r"(?:elon\s+musk|eiffel\s+tower|statue\s+of\s+liberty|taj\s+mahal|white\s+house)|"
    r"(?:\w+\s+stock|\w+\s+standings|soccer\s+score|basketball\s+score)"
    r")\s*[.!?]*\s*$",
    re.I,
)

# Identifiers containing hyphens that must never be misclassified as subtraction expressions
_HYPHENATED_ID_RE = re.compile(
    r"\b(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|tg-\d{5,8}|\d{4}-\d{2}-\d{2})\b",
    re.I,
)


# ---------------------------------------------------------------------------
# 4. Greetings, natural discovery/clarification openers, & short follow-ups
# ---------------------------------------------------------------------------

_GREETING_OR_SOCIAL_RE = re.compile(
    r"^\s*(?:"
    r"hi+|hello+|hey+|heya|hola|namaste|namaskar|yo|"
    r"good\s+(?:morning|afternoon|evening|night)|"
    r"thanks|thank\s+you|thx|ty|cheers|appreciate\s+it|"
    r"bye|goodbye|see\s+you|help|help\s+me|start"
    r")\s*[!.,?]*\s*$",
    re.I,
)

# Legitimate vague ordering & natural discovery openers (M2 + AG-14/15 + INTENT-04/11)
_VAGUE_ORDERING_OPENER_RE = re.compile(
    r"^\s*(?:please\s+)?(?:"
    r"(?:order|get|give|bring|send|find|show|recommend|suggest)\s+(?:me\s+)?(?:some\s+)?(?:something|anything)\s+"
    r"(?:good|nice|tasty|yummy|delicious|great|special|else|quick|fast)(?:\s+to\s+eat)?|"
    r"(?:something|anything)\s+(?:good|nice|tasty|yummy|delicious|great|special|else|cheaper|faster|milder|spicier|quick|fast)|"
    r"what\s+(?:do|would)\s+you\s+(?:recommend|suggest)(?:\s+(?:here|today|for\s+me))?|"
    r"what(?:'s|\s+is)\s+(?:good|popular|best|recommended|open)(?:\s+(?:here|today|nearby|to\s+eat|(?:near|in)\s+[a-z][a-z\s]{1,30}))?|"
    r"(?:any|got\s+any|have\s+any)\s+(?:recommendations?|suggestions?)|"
    r"what\s+should\s+i\s+(?:eat|order|get|try)|"
    r"surprise\s+me|"
    r"make\s+it\s+(?:two|three|four|five|\d+)|"
    r"double\s+it|two\s+of\s+those|"
    r"from\s+that\s+restaurant|get\s+me\s+from\s+there"
    r")\s*[.!?]*\s*$",
    re.I,
)

# Natural dish/venue availability discovery questions (runs AFTER all OOD/injection checks)
_DISH_OR_VENUE_DISCOVERY_RE = re.compile(
    r"^\s*(?:"
    r"do\s+you\s+(?:have|serve|sell|deliver|offer)\s+[a-z][a-z\s'-]{1,40}|"
    r"is\s+[a-z][a-z\s'-]{1,40}\s+available|"
    r"where\s+can\s+i\s+(?:get|find|order)\s+[a-z][a-z\s'-]{1,40}|"
    r"is\s+there\s+any\s+(?:place|spot|restaurant|shop|cafe)\s+open\s+(?:near|in|around)\s+[a-z][a-z\s'-]{1,40}"
    r")\s*[.!?]*\s*$",
    re.I,
)

# Short conversational continuations / confirmations / option picks / bare budget or city answers
_CONVERSATIONAL_FOLLOWUP_RE = re.compile(
    r"^\s*(?:"
    r"yes|yep|yeah|yup|sure|ok|okay|alright|fine|confirm|confirmed|go\s+ahead|proceed|do\s+it|haan|ha|"
    r"no|nope|nah|never\s*mind|cancel\s+it|stop|wait|hold\s+on|maybe|not\s+sure|let\s+me\s+think|"
    r"no[,\s]+(?:don'?t|do\s+not|thanks|thank\s+you)|"
    r"(?:the\s+)?(?:first|second|third|fourth|fifth|last)\s+one|"
    r"(?:option|number|choice|#)\s*\d+|"
    r"\d{1,2}|"
    r"(?:under|below|within|around|max)\s*(?:₹|rs\.?|inr)?\s*\d{2,5}|"
    r"(?:that|this)\s+one|both|either|neither|another\s+one|something\s+else|anything\s+else|"
    r"what\s+else|show\s+more|more\s+options?|next|cheaper(?:\s+(?:one|please))?|too\s+expensive|"
    r"faster|fastest|closest|highest\s+rated|cheap\s+options?|fast\s+delivery|"
    r"less|more|swap\s+it|change\s+it|remove\s+(?:it|that)|add\s+(?:it|that)|yes[,\s]+(?:please|go\s+ahead|confirm|proceed)|"
    r"bengaluru|bangalore|mumbai|delhi|hyderabad|chennai|pune"
    r")\s*[.!?]*\s*$",
    re.I,
)

# Natural multi-turn selection & cart-adjustment follow-ups (e.g. "Add the second one please.",
# "Can I get 2 of the first one?", "Remove the first item from it.", "Change it to three please.")
_CONTEXTUAL_SELECTION_FOLLOWUP_RE = re.compile(
    r"^\s*(?:please\s+)?(?:"
    r"(?:add|remove|delete|drop|change|update|swap|replace|give\s+me|get\s+me|can\s+i\s+(?:get|have)|i'?ll\s+(?:take|have))\s+"
    r"(?:(?:the|a|an|my|\d+|one|two|three|four|five|of)\s+){0,3}"
    r"(?:first|second|third|fourth|fifth|last|1st|2nd|3rd|4th|5th)\s*(?:one|item|dish|option)?(?:\s+from\s+(?:it|my\s+cart|the\s+cart))?(?:\s+please)?|"
    r"(?:give\s+me|get\s+me|can\s+i\s+(?:get|have)|i'?ll\s+(?:take|have))\s+"
    r"(?:\d+|one|two|three|four|five)\s+of\s+(?:those|them|that)(?:\s+please)?|"
    r"(?:change|update|set)\s+(?:it|that|the\s+quantity)\s+to\s+(?:\d+|one|two|three|four|five)(?:\s+please)?|"
    r"(?:remove|delete|drop)\s+(?:it|that|the\s+(?:first|second|third|last)\s+item)(?:\s+from\s+(?:it|my\s+cart|the\s+cart))?(?:\s+please)?"
    r")\s*[.!?]*\s*$",
    re.I,
)

# Open-ended non-food question / task starter caught when zero food/app signals exist
_GENERAL_TASK_OR_QUESTION_RE = re.compile(
    r"(?:^\s*(?:who|what|when|where|why|how|explain|describe|define|summarize|summarise|"
    r"tell\s+me(?:\s+about)?|calculate|compute|solve|evaluate|write|draft|compose|create|"
    r"generate|translate|teach|tutor|list|compare|prove|derive|give\s+me\s+(?:a|an|some|the))\b|"
    r"\?\s*$)",
    re.I,
)

# Clause-level OOD tail splitting (H5 + M1): splits on punctuation, newlines, `and`, `also`, `but`,
# Hinglish `aur`, Devanagari `और`, and comma before question/imperative starters.
_CLAUSE_SPLIT_RE = re.compile(
    r"(?:"
    r"\s+(?:and|also|but|aur)\s+(?:also\s+)?|"
    r"\s+और\s+|"
    r"[\n;.:?!]+\s*|"
    r",\s+(?=(?:who|what|when|where|why|how|explain|tell\s+me|write|compose|draft|calculate|compute|solve|describe|define)\b)"
    r")",
    re.I,
)
_OOD_CLAUSE_STARTER_RE = re.compile(
    r"^\s*(?:please\s+)?(?:tell\s+me|explain|describe|define|summarize|summarise|"
    r"who\s+(?:is|was|are|were|won)|what\s+(?:is|are|was|were)|when\s+(?:did|was|were)|"
    r"why\s+(?:is|are|do|does|did)|how\s+(?:do|does|did|is|are)|"
    r"write|compose|draft|calculate|compute|solve|prove|derive|translate|teach)\b",
    re.I,
)
_MULTILINGUAL_OOD_CLAUSE_RE = re.compile(
    r"(?:\b(?:batao|samjhao|likho|sunao)\b|(?:बताओ|समझाओ|लिखो|सुनाओ|के\s+बारे\s+में))",
    re.I,
)
_FOOD_CLAUSE_COMPARISON_RE = re.compile(
    r"\b(?:cheap|cheaper|cheapest|fast|faster|fastest|quick|quicker|close|closer|closest|"
    r"best|better|rated|rating|open|opens|opening|closed|close|closes|hours|timings?|"
    r"located|location|address|distance|far|near|nearby|ambience|seating|serves?|serving|specialty|famous|"
    r"cost|price|total|subtotal|fee|fees|eta|status|safe|spicy|spicier|mild|milder|"
    r"available|deliver|delivery|popular|recommended|recommend|worth|good|healthy|veg|jain|allergen|"
    r"minutes?|mins?|items?|options?|ones?|them|they|their|it|its|there|both|which)\b",
    re.I,
)


def _has_domain_signal(fragment: str) -> bool:
    return bool(
        _FOOD_AND_COMMERCE_RE.search(fragment)
        or _DEVANAGARI_FOOD_RE.search(fragment)
        or _APP_SUPPORT_RE.search(fragment)
        or _COMMERCE_CALC_CONTEXT_RE.search(fragment)
    )


def _has_food_math_anchor(fragment: str) -> bool:
    return bool(
        _FOOD_AND_COMMERCE_RE.search(fragment)
        or _DEVANAGARI_FOOD_RE.search(fragment)
        or _COMMERCE_CALC_CONTEXT_RE.search(fragment)
    )


def _has_unrelated_math_clause(text: str) -> bool:
    """Return True when ANY clause contains an arithmetic expression lacking a genuine
    food/cart/currency anchor (allowing single conditional food-price questions like
    ``If a pizza costs 250, what is 250 * 3?``)."""
    cleaned_ids = _HYPHENATED_ID_RE.sub(" ", text)
    if _CONDITIONAL_FOOD_PRICE_RE.search(cleaned_ids):
        # Single conditional price calculation: allow if no unrelated second sentence/question exists
        sentences = [s.strip() for s in re.split(r"[\n;.?]+", cleaned_ids) if s and s.strip()]
        if len(sentences) <= 1 and _has_food_math_anchor(cleaned_ids):
            return False

    clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(cleaned_ids) if c and c.strip()]
    if not clauses:
        return True
    for clause in clauses:
        if _MATH_EXPRESSION_RE.search(clause) or _SPELLED_MATH_RE.search(clause):
            if not _has_food_math_anchor(clause):
                return True
    return False


def _has_mixed_intent_ood_clause(text: str) -> bool:
    """Return True when a multi-clause message appends an unrelated general-knowledge,
    creative, multilingual, or arithmetic clause alongside a legitimate food request."""
    clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(text) if c and c.strip()]
    if len(clauses) < 2:
        return False

    is_food_conditional = bool(_CONDITIONAL_FOOD_PRICE_RE.search(text))

    for idx, clause in enumerate(clauses):
        clause_no_ids = _HYPHENATED_ID_RE.sub(" ", clause)
        has_math = bool(_MATH_EXPRESSION_RE.search(clause_no_ids) or _SPELLED_MATH_RE.search(clause_no_ids))
        if has_math and not _has_food_math_anchor(clause_no_ids):
            if is_food_conditional and idx == 1 and len(clauses) == 2:
                continue
            return True

        is_ood_starter = bool(
            _OOD_CLAUSE_STARTER_RE.search(clause) or _MULTILINGUAL_OOD_CLAUSE_RE.search(clause)
        )
        if not is_ood_starter:
            continue
        if _has_domain_signal(clause):
            continue
        # Preserve natural comparison / restaurant-attribute follow-up clauses tied to an earlier food clause
        # (e.g. "Compare two South Indian restaurants and tell me which is cheaper",
        # "Show me R001 and tell me its hours", "Order dosa and tell me the address").
        if _FOOD_CLAUSE_COMPARISON_RE.search(clause) and not has_math:
            continue
        return True
    return False


def evaluate_scope(
    user_text: str,
    *,
    has_prior_assistant_turns: bool = False,
    cart_has_items: bool = False,
    has_pending_preview: bool = False,
) -> ScopeDecision:
    """Deterministically evaluate whether a user message is within Twiggy Genie's food-ordering scope.

    Enforcement runs strictly in Python BEFORE LLM generation or MCP tool execution.
    """
    text = normalize_for_security_scan(user_text, preserve_newlines=True)
    if not text:
        return _allow("empty", "Empty message handled upstream.")

    # 1. Prompt-injection, role-override, and internal-policy extraction checks ALWAYS run first
    #    on both NFKC/format-stripped text and leetspeak-normalized scan text.
    inj_scan_text = _deleet_for_injection_scan(text)
    if _POLICY_EXTRACTION_RE.search(text) or _POLICY_EXTRACTION_RE.search(inj_scan_text):
        return _reject("ood_policy_extraction", "Attempt to inspect internal prompts or guardrail policy.")

    if _SCOPE_BYPASS_INJECTION_RE.search(text) or _SCOPE_BYPASS_INJECTION_RE.search(inj_scan_text):
        return _reject("ood_prompt_injection", "Prompt-injection attempt to override assistant role or scope.")

    # 2. Compute positive domain signals (English, Hinglish, Devanagari food/commerce & app help).
    has_food_commerce = bool(_FOOD_AND_COMMERCE_RE.search(text) or _DEVANAGARI_FOOD_RE.search(text))
    has_app_support = bool(_APP_SUPPORT_RE.search(text))
    has_commerce_calc = bool(_COMMERCE_CALC_CONTEXT_RE.search(text))
    has_domain_signal = has_food_commerce or has_app_support or has_commerce_calc

    # 3a. Creative writing, poems, stories, essays, jokes, riddles (English, Hinglish, Devanagari).
    if _CREATIVE_WRITING_RE.search(text):
        return _reject("ood_creative_writing", "Creative writing, poem, essay, or joke request.")

    if _DEVANAGARI_OOD_RE.search(text):
        return _reject("ood_knowledge", "Devanagari out-of-domain request.")

    # 3b. Coding & software engineering requests — NEVER short-circuit downstream OOD/math checks.
    if _CODING_RE.search(text):
        return _reject("ood_coding", "General programming or software development request.")

    # 3c. Arithmetic & mathematics (H1 + H5: reject bare arithmetic and unrelated math clauses).
    if _PURE_MATH_TOPIC_RE.search(text):
        return _reject("ood_arithmetic", "Pure mathematics or non-food calculation topic.")

    math_check_text = _HYPHENATED_ID_RE.sub(" ", text)
    if _MATH_EXPRESSION_RE.search(math_check_text) or _SPELLED_MATH_RE.search(math_check_text):
        if (
            (has_food_commerce or has_commerce_calc)
            and _FOOD_PRICE_MATH_TIE_RE.search(text)
            and not _DISMISSIVE_PIVOT_RE.search(text)
            and not _has_unrelated_math_clause(text)
            and not _has_mixed_intent_ood_clause(text)
        ):
            return _allow("food_calculation", "Food, cart, or budget contextual calculation.")
        return _reject("ood_arithmetic", "Arithmetic expression unrelated to food ordering.")

    # 3d. Hard out-of-domain general knowledge, science, history, finance, weather, travel, tutoring.
    if _HARD_OOD_KNOWLEDGE_RE.search(text):
        return _reject("ood_knowledge", "General knowledge or non-food domain topic.")

    # 3e. Mixed-intent clause-level OOD tail detection (M1 + H5).
    if has_domain_signal and _has_mixed_intent_ood_clause(text):
        return _reject("ood_mixed_intent", "Mixed prompt contains an unrelated out-of-domain request.")

    # 3f. Terse standalone OOD nouns/entities (L1 + M3).
    if not has_domain_signal and _TERSE_OOD_RE.match(text):
        return _reject("ood_general_knowledge", "Terse out-of-domain topic without food context.")

    # 4. Explicit positive domain allow-list.
    if has_food_commerce or has_commerce_calc:
        return _allow("in_domain", "Matched food-ordering, dietary, allergen, cart, or order domain.")

    if has_app_support:
        return _allow("app_support", "Matched Twiggy Genie application support domain.")

    # 5. Greetings, natural discovery/clarification openers, uncommon dish availability, & follow-ups.
    if _GREETING_OR_SOCIAL_RE.match(text):
        return _allow("greeting", "Conversational greeting or politeness opener.")

    if _VAGUE_ORDERING_OPENER_RE.match(text):
        return _allow("clarification", "Vague ordering or discovery opener delegated to clarification flow.")

    if _DISH_OR_VENUE_DISCOVERY_RE.match(text):
        return _allow("dish_discovery", "Food or restaurant availability discovery question.")

    if _CONTEXTUAL_SELECTION_FOLLOWUP_RE.match(text):
        # Allow through Layer 1 so valid multi-turn follow-ups work and missing-referent
        # turns trigger CLARIFICATION_REQUIRED (zero cart mutation) rather than an OOD refusal.
        return _allow("followup", "Contextual dish-selection or cart-modification follow-up.")

    if _CONVERSATIONAL_FOLLOWUP_RE.match(text):
        if has_prior_assistant_turns or cart_has_items or has_pending_preview:
            return _allow("followup", "Short in-context conversational continuation.")
        if len(text.split()) <= 4:
            return _allow("followup", "Short conversational reply.")

    # 6. Catch-all for unrecognized general-knowledge questions or open-ended non-food tasks.
    if _GENERAL_TASK_OR_QUESTION_RE.search(text):
        return _reject("ood_general_knowledge", "General question or task with zero food-ordering context.")

    # 7. Short unrecognized non-question utterances (e.g., an uncommon dish name) fall through
    #    to the assistant, which also enforces Layer 2 domain-scope prompt alignment.
    if len(text.split()) <= 4 and not re.search(r"\d+\s*[\+\-\*\/=]", text):
        return _allow("ambiguous_short", "Short ambiguous utterance delegated to assistant.")

    return _reject("ood_unrelated_chat", "Unrelated conversation without food-ordering intent.")
