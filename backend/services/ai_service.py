import requests

OLLAMA_URL = "http://localhost:11434/api/chat"
MODEL = "llama3"

def query_model(prompt):
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": "You are a coding assistant that fixes Python errors."},
            {"role": "user", "content": prompt}
        ],
        "stream": False
    }

    response = requests.post(OLLAMA_URL, json=payload)
    response.raise_for_status()

    data = response.json()
    return data["message"]["content"]