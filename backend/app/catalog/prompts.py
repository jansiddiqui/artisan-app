"""Prompts for the catalog workflow. Fill with str.format(); no literal braces inside."""

EXTRACT = """You are cataloguing a handmade product from a single photo for an Indian artisan marketplace.

Describe ONLY what is visible in the photo. Return one attribute for each of:
category, product_type, colors, shape, pattern, visible_materials, design_features, possible_uses.

For every attribute give:
- value: short and concrete. Use "unknown" if the photo does not show it.
- provenance:
    "visible"  = clearly seen in the photo (e.g. colour, shape, painted pattern)
    "inferred" = a reasonable guess that the photo does not prove
    "unknown"  = cannot tell
- confidence: 0 to 1.

Strict rules:
- Material, technique, origin/region and size/dimensions must be "unknown" unless they are
  obvious from the image itself. Never guess where it was made or how it was made.
- possible_uses is always "inferred" at most.

Then write questions_for_artisan: short, simple questions about things the photo cannot show.
Always ask about material, size/dimensions, technique (how it was made), region/origin, and care
instructions, plus anything else a buyer would need to know.
"""

GENERATE = """Write an e-commerce product listing for a handmade product sold by an Indian artisan.

VERIFIED FACTS (you may state these directly):
{facts}

UNCERTAIN OBSERVATIONS (optional; if used, you MUST hedge with words like "appears to"):
{uncertain}

Rules:
- Use ONLY the facts above. Do not add anything else.
- Never invent maker history, the artisan's story, origin/region, technique, materials,
  dimensions, weight, certifications or care instructions that are not in the facts.
- Do not mention any price, discount or delivery promise.
- Keep the description warm but factual, 2 to 5 sentences.
- specifications: "Name: value" strings, only from the facts.
- claims: list EVERY atomic factual claim the title, description, specifications and
  features make, one short claim per item (e.g. "The vase is made of terracotta").
{feedback}"""

GENERATE_FEEDBACK = """
IMPORTANT: your previous version contained these claims that are NOT supported by the facts.
Remove them completely and do not replace them with other unsupported claims:
{unsupported}
"""

VERIFY = """You are a strict fact-checker for a product listing.

EVIDENCE
Visible in the photo:
{visible}
Uncertain observations (support only hedged claims such as "appears to be ..."):
{uncertain}
Provided by the artisan:
{facts}
{photo_note}

LISTING
{listing}

CLAIMS TO CHECK
{claims}

For each claim decide whether the evidence supports it.
- If the claims list says NONE, first split the listing's title, description, specifications
  and features into atomic factual claims, then check each one.
- supported=true only if the evidence clearly states or shows it. Be strict: material,
  origin, technique, dimensions, maker history and quality promises need explicit evidence.
- A hedged claim ("appears to be X") is supported if it matches an uncertain observation
  or is visible in the photo.
- Purely subjective wording ("beautiful", "a lovely gift") is not a factual claim: do not
  create checks for it when splitting the text yourself.
- source: "visible_attribute" (photo / visible attributes), "artisan_fact", or "none" if unsupported.
- reason: one short sentence.
Return one check per claim, with the claim text copied exactly.
"""

VERIFY_PHOTO_NOTE = "The product photo is attached as additional evidence of what is visible."
VERIFY_NO_PHOTO_NOTE = ("No photo is attached: what the photo shows is listed above under "
                        "\"Visible in the photo\" and \"Uncertain observations\".")

TRANSLATE = """Translate this product listing JSON from English to {language}.

Rules:
- Return compact JSON with exactly the same keys (in English) and the same number of list items.
- Translate all values naturally for Indian buyers; {script_rule}
- Keep all numbers, prices, measurements and units exactly as written (e.g. "20 cm", "500").
- Do not add or remove any information.

LISTING JSON:
{listing}
"""

TRANSLATE_LANGS = {
    "hi": ("Hindi", "write Hindi in Devanagari script."),
    "pa": ("Punjabi", "write Punjabi in Gurmukhi script (not Shahmukhi, not Latin)."),
}

# b0 baseline: one plain prompt, no schema. Output parsed from the labelled lines.
B0 = """Write an attractive e-commerce product listing for this handmade product photo.

Format your answer exactly like this:
TITLE: <title>
DESCRIPTION: <description>
TAGS: <comma-separated tags>
"""
