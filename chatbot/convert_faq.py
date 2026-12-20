import re
import json

input_file = "promotionz_faq.js"
output_file = "chatbot/knowledge_base.json"

with open(input_file, "r", encoding="utf-8") as file:
    content = file.read()

# Extract only the knowledgeBase array
start = content.index("[")
end = content.rindex("]") + 1
data = content[start:end]

# Remove JavaScript comments
data = re.sub(r"//.*", "", data)

# Convert JavaScript object keys to JSON keys
data = re.sub(
    r'(\{|,)\s*(id|question|keywords|answer|confidence)\s*:',
    r'\1 "\2":',
    data
)

# Remove trailing commas
data = re.sub(r",\s*([}\]])", r"\1", data)

try:
    faq_data = json.loads(data)

except json.JSONDecodeError as e:
    print("ERROR while converting FAQ file")
    print(f"Line: {e.lineno}")
    print(f"Column: {e.colno}")

    lines = data.splitlines()
    line = e.lineno - 1

    print("\nProblem area:")
    for i in range(max(0, line - 2), min(len(lines), line + 3)):
        print(f"{i + 1}: {lines[i]}")

    raise

with open(output_file, "w", encoding="utf-8") as file:
    json.dump(faq_data, file, indent=2, ensure_ascii=False)

print(f"Successfully converted {len(faq_data)} FAQs.")
print(f"Created: {output_file}")