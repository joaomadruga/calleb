"""Generate synthetic Brazilian Portuguese fine-tuning cases for Calleb.

Two tasks, in the same chat format the app sends to the model:
- menu decisions: phone-menu speech -> {"action", "digits", "reason"} JSON;
- voice turns: Calleb speaking as the customer once a representative answers.

Cases are built from varied templates (sectors, menu wordings, number words, speech
recognition errors) with a fixed seed, so the file is reproducible.

    uv run python scripts/finetune/generate_synthetic.py --count 1500
"""

import argparse
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.agents.decision import Decision, apply_navigation_policy  # noqa: E402
from src.agents.prompt import DECISION_PROMPT, voice_handoff_instructions  # noqa: E402
from src.core.goal import Goal  # noqa: E402

NUMBER_WORDS = ["zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove"]
PRESS = ["digite", "tecle", "pressione", "aperte", "disque"]
PRESS_FORMS = [
    "Para {option}, {press} {key}.",
    "Se você deseja {option}, {press} {key}.",
    "{Press} {key} para {option}.",
    "Para {option}, {press} a opção {key}.",
    "Caso queira {option}, {press} {key}.",
]
HUMAN_OPTIONS = [
    "falar com um atendente", "falar com um de nossos atendentes", "falar com um especialista",
    "ser atendido por um de nossos consultores", "falar com a nossa central de relacionamento",
    "falar com um operador", "atendimento pessoal",
]
WELCOMES = [
    "Olá, seja bem-vindo à {company}.", "Bem-vindo ao atendimento {company}.", "{company}, bom dia.",
    "Obrigado por ligar para a {company}.", "Você ligou para a central de atendimento {company}.",
    "Olá! Este é o atendimento digital da {company}.",
]
HOLD = [
    "Por favor, aguarde enquanto transferimos sua ligação.", "Sua ligação é muito importante para nós. Aguarde na linha.",
    "Em instantes você será atendido.", "Todos os nossos atendentes estão ocupados no momento. Por favor, aguarde.",
    "Esta ligação pode ser gravada para garantir a qualidade do atendimento.",
    "Aguarde, estamos localizando o melhor atendente para você.", "Transferindo.",
    "Sua posição na fila é a terceira. Continue na linha.", "Um momento, por favor.",
]
CLOSED = [
    "Nosso horário de atendimento é de segunda a sexta, das oito às dezoito horas. Ligue novamente nesse horário. Obrigado.",
    "No momento não há atendentes disponíveis. Por favor, ligue mais tarde. Até logo.",
    "Opção inválida. Sua ligação será encerrada. Obrigado por ligar.",
    "Este número não recebe ligações. Obrigado.",
    "Nossa central está fechada devido ao feriado. Retornaremos no próximo dia útil.",
]
GREETINGS = [
    "{company}, bom dia, meu nome é {name}. Em que posso ajudar?", "Boa tarde, {name} falando. Como posso ajudar?",
    "Alô? Pois não, em que posso te ajudar?", "Central de atendimento, {name}, boa noite.",
    "Oi, aqui é {name}, da {company}. Com quem eu falo?", "Bom dia, você está falando com {name}. Qual o motivo do contato?",
    "{company}, {name}, bom dia.", "Olá, tudo bem? Aqui é {name}. Como posso te ajudar hoje?",
]
NAMES = ["Carla", "Rafael", "Juliana", "Marcos", "Patrícia", "Lucas", "Fernanda", "Diego", "Aline", "Bruno", "Camila", "Thiago"]

# Sector -> company names, menu options (label, phrase) and goals that map to an option label.
SECTORS = {
    "entregas": {
        "companies": ["Rápido Entregas", "LogBrasil", "Entrega Já", "Transporte Sul"],
        "options": [("rastreio", "rastrear seu pedido"), ("entrega", "assuntos de entrega"), ("troca", "trocas e devoluções"),
                    ("financeiro", "questões financeiras"), ("parceiro", "falar sobre parcerias")],
        "goals": [("entrega", "Remarcar a entrega do meu pedido para sexta-feira", "O pedido é o {order} e a entrega está marcada para quinta-feira"),
                  ("rastreio", "Saber onde está o meu pedido", "O pedido é o {order} e está atrasado há três dias"),
                  ("troca", "Trocar um produto que veio com defeito", "O pedido {order} chegou com a tela quebrada")],
    },
    "banco": {
        "companies": ["Banco Horizonte", "Banco Popular", "FinBank", "Caixa Norte"],
        "options": [("cartao", "assuntos de cartão de crédito"), ("conta", "conta corrente e saldo"), ("emprestimo", "empréstimos e financiamentos"),
                    ("pix", "Pix e transferências"), ("seguro", "seguros"), ("bloqueio", "bloquear seu cartão por perda ou roubo")],
        "goals": [("cartao", "Contestar uma compra que não reconheço no cartão", "A compra é de {value} reais do dia 12"),
                  ("bloqueio", "Bloquear meu cartão que foi roubado", "O cartão termina em {last4}"),
                  ("emprestimo", "Negociar as parcelas do meu empréstimo", "O contrato é o {order}")],
    },
    "telecom": {
        "companies": ["VivaNet", "Conecta Telecom", "Onda Fibra", "Sinal Móvel"],
        "options": [("internet", "problemas com a internet"), ("fatura", "segunda via de fatura e pagamentos"), ("plano", "mudar de plano"),
                    ("cancelamento", "cancelar seu serviço"), ("celular", "telefonia móvel"), ("tv", "TV por assinatura")],
        "goals": [("internet", "Resolver a internet que está caindo toda noite", "O protocolo anterior é {order}"),
                  ("fatura", "Pedir a segunda via da fatura deste mês", "O CPF do titular é {cpf}"),
                  ("cancelamento", "Cancelar o plano de TV", "O contrato está no nome do titular desde 2021")],
    },
    "saude": {
        "companies": ["Saúde Mais", "Clínica Vida", "Plano Bem-Estar", "Hospital Central"],
        "options": [("consulta", "agendar consultas"), ("exame", "resultados de exames"), ("autorizacao", "autorização de procedimentos"),
                    ("reembolso", "reembolso"), ("carteirinha", "segunda via da carteirinha")],
        "goals": [("consulta", "Marcar uma consulta com cardiologista para a próxima semana", "A carteirinha é {order}"),
                  ("autorizacao", "Saber se a cirurgia foi autorizada", "O pedido de autorização é {order}"),
                  ("reembolso", "Acompanhar meu pedido de reembolso", "O protocolo é {order}")],
    },
    "varejo": {
        "companies": ["Loja Mega", "Casa & Cia", "Moda Total", "EletroShop"],
        "options": [("pedido", "acompanhar seu pedido"), ("troca", "trocas e devoluções"), ("garantia", "garantia e assistência técnica"),
                    ("pagamento", "pagamentos e reembolsos"), ("loja", "informações sobre lojas físicas")],
        "goals": [("garantia", "Acionar a garantia da geladeira que parou de gelar", "A nota fiscal é {order}"),
                  ("pagamento", "Receber o estorno de uma compra cancelada", "O pedido cancelado é o {order}"),
                  ("pedido", "Confirmar a data de entrega do sofá", "O pedido é o {order}")],
    },
    "servicos": {
        "companies": ["Companhia de Água", "Energia Estadual", "Gás Fácil", "Prefeitura Atende"],
        "options": [("falta", "falta de energia ou de água"), ("conta", "segunda via de conta"), ("ligacao", "pedir uma nova ligação"),
                    ("religacao", "religação após pagamento"), ("ouvidoria", "ouvidoria")],
        "goals": [("religacao", "Pedir a religação da energia, que já paguei", "A conta paga é a de número {order}"),
                  ("falta", "Avisar que está faltando água na minha rua", "O endereço é Rua das Flores, 120"),
                  ("conta", "Pedir a segunda via da conta de luz", "A instalação é {order}")],
    },
}

# Speech-recognition errors seen in real calls: keypad words misheard, missing accents, run-ons.
ASR_SWAPS = [
    (r"\bdigite (\d)\b", lambda m: f"de GT{m.group(1)}"), (r"\bdigite\b", lambda m: "digito"),
    (r"\btecle\b", lambda m: "tecla"), (r"\bpressione\b", lambda m: "precione"), (r"\batendente\b", lambda m: "atendimento"),
    (r"\bCentral de atendimento\b", lambda m: "Entretenimento"), (r"ç", lambda m: "c"), (r"ã", lambda m: "a"),
]


def digits_text(key: str, rng: random.Random) -> str:
    return NUMBER_WORDS[int(key)] if key.isdigit() and rng.random() < 0.3 else key


def option_line(option: str, key: str, rng: random.Random) -> str:
    press = rng.choice(PRESS)
    form = rng.choice(PRESS_FORMS)
    return form.format(option=option, press=press, Press=press.capitalize(), key=digits_text(key, rng))


def asr_noise(text: str, rng: random.Random, rate: float) -> str:
    if rng.random() >= rate:
        return text
    pattern, replace = rng.choice(ASR_SWAPS)
    return re.sub(pattern, replace, text, count=1)


def fill(template: str, rng: random.Random) -> str:
    return template.format(order=rng.randint(10000, 999999), value=rng.randint(30, 2000),
                           last4=rng.randint(1000, 9999), cpf=f"{rng.randint(100, 999)}.{rng.randint(100, 999)}.{rng.randint(100, 999)}-{rng.randint(10, 99)}")


def decision_messages(goal: Goal, transcript: str, history: list[str], decision: Decision) -> dict:
    prompt = DECISION_PROMPT.format_messages(goal=goal.for_prompt(), transcript=transcript, history="\n".join(history[-8:]))
    messages = [{"role": "system" if m.type == "system" else "user", "content": m.content} for m in prompt]
    messages.append({"role": "assistant", "content": json.dumps(decision.model_dump(), ensure_ascii=False)})
    return {"messages": messages}


def menu_case(rng: random.Random) -> dict:
    sector = SECTORS[rng.choice(list(SECTORS))]
    company = rng.choice(sector["companies"])
    label, objective, context = rng.choice(sector["goals"])
    reach_human = rng.random() < 0.6
    goal = Goal(objective=objective, context=fill(context, rng), reach_human=reach_human)

    options = rng.sample(sector["options"], k=min(len(sector["options"]), rng.randint(3, 5)))
    if label not in [o[0] for o in options]:
        options[rng.randrange(len(options))] = next(o for o in sector["options"] if o[0] == label)
    keys = rng.sample(list("123456789"), k=len(options))
    human_key = None
    if rng.random() < 0.55:
        human_key = rng.choice(["0", "9", "8"] + [k for k in "1234567" if k not in keys])
        human_key = human_key if human_key not in keys else "0"
    lines = [option_line(phrase, key, rng) for (_, phrase), key in zip(options, keys)]
    if human_key:
        lines.insert(rng.randint(0, len(lines)), option_line(rng.choice(HUMAN_OPTIONS), human_key, rng))
    welcome = rng.choice(WELCOMES).format(company=company)
    transcript = asr_noise(" ".join(([welcome] if rng.random() < 0.6 else []) + lines), rng, 0.15)

    if reach_human and human_key:
        decision = Decision(action="digits", digits=human_key, reason="Direct option to reach a human representative")
    else:
        key = keys[[o[0] for o in options].index(label)]
        decision = Decision(action="digits", digits=key, reason="Option that matches the user's goal")
    # Keys the garbled transcript no longer offers clearly must not be pressed.
    if not re.search(rf"(?<!\d){decision.digits}(?!\d)|\b{NUMBER_WORDS[int(decision.digits)]}\b", transcript):
        decision = Decision(action="wait", reason="The menu option is unclear; listen again")
    decision = apply_navigation_policy(goal, transcript, decision)
    history = [rng.choice(WELCOMES).format(company=company)] if rng.random() < 0.3 else []
    return decision_messages(goal, transcript, history, decision)


def simple_case(rng: random.Random) -> dict:
    sector = SECTORS[rng.choice(list(SECTORS))]
    company = rng.choice(sector["companies"])
    _, objective, context = rng.choice(sector["goals"])
    goal = Goal(objective=objective, context=fill(context, rng), reach_human=rng.random() < 0.7)
    kind = rng.choices(["hold", "closed", "greeting", "partial", "welcome"], weights=[3, 1.5, 4, 1, 1.5])[0]
    if kind == "hold":
        transcript, decision = rng.choice(HOLD), Decision(action="wait", reason="Recorded hold message, not a person")
    elif kind == "closed":
        transcript, decision = rng.choice(CLOSED), Decision(action="hangup", reason="The service is closed or ended the call")
    elif kind == "greeting":
        transcript = asr_noise(rng.choice(GREETINGS).format(company=company, name=rng.choice(NAMES)), rng, 0.15)
        decision = Decision(action="voice", reason="A person answered and is ready to help")
    elif kind == "partial":
        transcript = rng.choice(["Para falar com", "Se você deseja", "Olá, bem-vindo à", "Para assuntos de"])
        decision = Decision(action="wait", reason="The speech is incomplete")
    else:
        transcript = rng.choice(WELCOMES).format(company=company)
        decision = Decision(action="wait", reason="Greeting only; no options yet")
    history = ["digits: 4"] if kind == "greeting" and rng.random() < 0.5 else []
    return decision_messages(goal, transcript, history, decision)


VOICE_SCENES = [
    # (representative turns, ideal customer replies); {objective}/{context}/{order}/{digits} are filled in.
    (["{greeting}"], ["{ask}"]),
    (["{greeting}", "Claro. Qual é o número do pedido?"], ["{ask}", "O número é {order}."]),
    (["{greeting}", "Pode repetir o número, falando um dígito por vez?"], ["{ask}", "Claro: {digits}."]),
    (["{greeting}", "Você já está falando com um atendente. O que precisa?"], ["{ask}", "Certo. {objective_sentence}"]),
    (["{greeting}", "Só um momento que eu vou verificar.", "Pronto, está resolvido. Algo mais?"],
     ["{ask}", "Tudo bem, eu aguardo.", "Não, era só isso. Muito obrigado, tchau! [END]"]),
    (["{greeting}", "Infelizmente não consigo fazer isso por telefone. Precisa ir até uma loja."],
     ["{ask}", "Entendi. Obrigado pela informação, até logo. [END]"]),
    (["{greeting}", "Qual é o seu nome completo?"], ["{ask}", "Prefiro não informar dados pessoais que eu não tenho aqui. Posso seguir só com o número {order}?"]),
]


def voice_case(rng: random.Random) -> dict:
    sector = SECTORS[rng.choice(list(SECTORS))]
    company = rng.choice(sector["companies"])
    _, objective, context_template = rng.choice(sector["goals"])
    order = str(rng.randint(10000, 999999))
    context = context_template.replace("{order}", order)
    context = fill(context, rng)
    goal = Goal(objective=objective, context=context, success_criteria="O atendente confirma a solicitação")
    reps, replies = rng.choice(VOICE_SCENES)
    greeting = rng.choice(GREETINGS).format(company=company, name=rng.choice(NAMES))
    objective_sentence = objective[0].upper() + objective[1:] + "."
    opener = rng.choice(["Bom dia!", "Olá, bom dia.", "Oi, tudo bem?", "Boa tarde."])
    values = {
        "greeting": greeting, "objective_sentence": objective_sentence, "order": order,
        "digits": ", ".join(order), "ask": f"{opener} Eu gostaria de {objective[0].lower() + objective[1:]}. {context}.",
    }
    instructions = voice_handoff_instructions(goal=goal.for_prompt(), menu_transcripts=[f"{rng.choice(PRESS).capitalize()} 0 para falar com um atendente."],
                                              decisions=["digits: 0", "voice: A person answered"], latest_transcript=greeting)
    messages = [{"role": "system", "content": instructions}]
    for rep, reply in zip(reps, replies):
        messages.append({"role": "user", "content": rep.format(**values)})
        messages.append({"role": "assistant", "content": reply.format(**values)})
    return {"messages": messages}


def generate(count: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    makers = [menu_case] * 9 + [simple_case] * 6 + [voice_case] * 5  # ~45% menus, 30% other speech, 25% voice
    cases, seen = [], set()
    while len(cases) < count:
        case = rng.choice(makers)(rng)
        key = json.dumps(case["messages"][1:], ensure_ascii=False)
        if key in seen:
            continue
        seen.add(key)
        case["source"] = "synthetic"
        cases.append(case)
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--count", type=int, default=1500)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", type=Path, default=ROOT / "data/finetune/synthetic.json")
    args = parser.parse_args()
    cases = generate(args.count, args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(cases, ensure_ascii=False, indent=1))
    print(f"wrote {len(cases)} cases to {args.out}")


if __name__ == "__main__":
    main()
