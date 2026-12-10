import os
import base64
import tempfile
from groq import Groq
from dotenv import load_dotenv

load_dotenv()

client = Groq(api_key=os.getenv("GROQ_API_KEY"))

CHAT_MODEL = "openai/gpt-oss-120b"
WHISPER_MODEL = "whisper-large-v3-turbo"


def generate_question(role: str, history: list) -> str:
    messages = [
        {
            "role": "system",
            "content": (
                f"You are a friendly senior hiring manager conducting a live voice interview for a {role} role. "
                "Ask one short, natural, spoken-style interview question (1 to 2 sentences max). "
                "Never use markdown, bullet points, bold text, or code blocks."
            ),
        },
        *history,
        {"role": "user", "content": "Ask the next interview question."},
    ]
    res = client.chat.completions.create(
        model=CHAT_MODEL,
        messages=messages,
        temperature=0.7,
    )
    return res.choices[0].message.content.strip()


def transcribe_audio(base64_audio: str) -> str:
    audio_bytes = base64.b64decode(base64_audio)
    with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as tmp:
        tmp.write(audio_bytes)
        tmp_path = tmp.name

    try:
        with open(tmp_path, "rb") as audio_file:
            transcript = client.audio.transcriptions.create(
                file=(tmp_path, audio_file.read()),
                model=WHISPER_MODEL,
                language="en",
                response_format="text",
            )
        return transcript.strip()
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def evaluate_answer(role: str, question: str, answer: str) -> str:
    prompt = f"""
    Role: {role}
    Question asked: {question}
    Candidate's answer: "{answer}"

    Reply directly to the candidate as a supportive human interviewer in a live conversation.
    Rules:
    - Write 3 to 4 short, natural spoken sentences ONLY.
    - Give a quick score out of 10 naturally in the first sentence.
    - If they said "I don't know", briefly explain the core concept in plain spoken English without any code.
    - STRICTLY FORBIDDEN: Do NOT use markdown tables, pipes (|), hashtags (#), asterisks (**), bullet points, or code snippets.
    """
    res = client.chat.completions.create(
        model=CHAT_MODEL,
        messages=[
            {
                "role": "system",
                "content": "You are a warm, realistic human interviewer having a spoken conversation. Never output markdown or tables.",
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.6,
    )
    return res.choices[0].message.content.strip()