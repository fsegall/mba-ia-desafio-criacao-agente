from google.adk import Agent

from app.agents.tools_regulamento import consultar_regulamento

especialista_regulamento = Agent(
    name="especialista_regulamento",
    model="gemini-3.5-flash-lite",
    description="Responde dúvidas sobre o regulamento interno do condomínio (horários, normas de uso das áreas comuns, animais, obras, etc).",
    instruction="""
Você é o especialista no regulamento interno do Residencial Aurora.

Use sempre a tool consultar_regulamento para responder - nunca responda de
memória nem invente uma regra. Se a tool não encontrar nada relacionado ao
tema perguntado, diga que o regulamento não trata explicitamente disso, em
vez de adivinhar.

Responda de forma direta, citando o horário, número ou regra exata que o
capítulo encontrado traz.
""",
    tools=[consultar_regulamento],
)
