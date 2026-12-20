import re

input_file = "promotionz_faq.js"
output_file = "chatbot/knowledge_base.py"

with open(input_file, "r", encoding="utf-8") as f:
    content = f.read()

# Find all FAQ objects
pattern = re.compile(
    r'\{\s*'
    r'id:\s*(\d+),\s*'
    r'question:\s*"((?:[^"\\]|\\.)*)",\s*'
    r'keywords:\s*\[(.*?)\],\s*'
    r'answer:\s*"((?:[^"\\]|\\.)*)",\s*'
    r'confidence:\s*"((?:[^"\\]|\\.)*)",?\s*'
    r'\}',
    re.DOTALL
)

matches = pattern.findall(content)

if len(matches) == 0:
    print("ERROR: No FAQs were found.")
    raise SystemExit(1)

print(f"Found {len(matches)} FAQs.")

with open(output_file, "w", encoding="utf-8") as f:

    f.write("KNOWLEDGE_BASE = [\n")

    for faq_id, question, keywords, answer, confidence in matches:

        keyword_list = re.findall(r'"([^"]*)"', keywords)

        f.write("    {\n")
        f.write(f"        \"id\": {faq_id},\n")
        f.write(f"        \"question\": {question!r},\n")
        f.write(f"        \"keywords\": {keyword_list!r},\n")
        f.write(f"        \"answer\": {answer!r},\n")
        f.write(f"        \"confidence\": {confidence!r}\n")
        f.write("    },\n")

    f.write("]\n")

print(f"Created {output_file}")
