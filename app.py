#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tapiocaria Expresso — backend Flask do delivery.

Stack:
  * Python 3 + Flask + SQLite
  * Pagamentos: Mercado Pago Pix (principal) e Stripe Checkout Cartão (secundário)
  * Frontend: HTML + CSS + JavaScript puro (sem framework)

Regras de ouro:
  * Nenhuma chave secreta é enviada ao frontend. Tudo fica em variáveis de ambiente.
  * O pedido é salvo como PENDENTE antes de gerar o pagamento.
  * O pedido só vira PAGO nos webhooks (/webhook/mercadopago e /webhook/stripe).
  * Valores são sempre tratados em centavos (inteiros) no servidor e no Stripe.

Rodar localmente:
    pip install -r requirements.txt
    cp .env.example .env   # preencha as chaves
    python app.py          # http://127.0.0.1:5000

Produção (Render):
    gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 60
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import wraps
from zoneinfo import ZoneInfo

import requests
import stripe
from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.middleware.proxy_fix import ProxyFix

# ---------------------------------------------------------------------------
# Configuração inicial
# ---------------------------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("tapiocaria")

TZ = ZoneInfo("America/Sao_Paulo")

MP_API = "https://api.mercadopago.com"

# Status possíveis de um pedido.
ST_PENDENTE = "PENDENTE"
ST_PAGO = "PAGO"
ST_PREPARANDO = "PREPARANDO"
ST_SAIU = "SAIU_ENTREGA"
ST_ENTREGUE = "ENTREGUE"
ST_CANCELADO = "CANCELADO"

STATUS_LABELS = {
    ST_PENDENTE: "Aguardando pagamento",
    ST_PAGO: "Pagamento confirmado",
    ST_PREPARANDO: "Preparando",
    ST_SAIU: "Saiu para entrega",
    ST_ENTREGUE: "Entregue",
    ST_CANCELADO: "Cancelado",
}
STATUS_BADGES = {
    ST_PENDENTE: "warning",
    ST_PAGO: "success",
    ST_PREPARANDO: "info",
    ST_SAIU: "info",
    ST_ENTREGUE: "success",
    ST_CANCELADO: "danger",
}

# Status que o admin pode aplicar manualmente.
# Um pedido PENDENTE nunca pode ser marcado como PAGO pelo admin: só o webhook faz isso.
ADMIN_STATUSES = [ST_PAGO, ST_PREPARANDO, ST_SAIU, ST_ENTREGUE, ST_CANCELADO]

PAID_GROUP = (ST_PAGO, ST_PREPARANDO, ST_SAIU, ST_ENTREGUE)

# Status que contam como "pagamento já confirmado" (para idempotência dos webhooks).
ALREADY_PAID = (ST_PAGO, ST_PREPARANDO, ST_SAIU, ST_ENTREGUE)

# ---------------------------------------------------------------------------
# Cardápio (preços em centavos — nunca use float para dinheiro)
# ---------------------------------------------------------------------------

CATEGORIES = ["Salgadas", "Doces", "Bebidas", "Combos"]

MENU = [
    {
        "id": "tapioca-carne-de-sol",
        "name": "Tapioca de Carne de Sol",
        "description": "Tapioca fininha recheada com carne de sol desfiada e refogada na manteiga de garrafa, queijo coalho derretido e cheiro-verde.",
        "price": 2490,
        "category": "Salgadas",
        "image": "img/carne-de-sol.jpg",
        "tag": "Mais pedida",
    },
    {
        "id": "tapioca-queijo-coalho",
        "name": "Tapioca de Queijo Coalho",
        "description": "Queijo coalho derretido até dourar na chapa, finalizado com orégano e um fio de azeite de oliva. Crocante por fora, puxa-puxa por dentro.",
        "price": 1990,
        "category": "Salgadas",
        "image": "img/queijo-coalho.jpg",
        "tag": "",
    },
    {
        "id": "tapioca-chocolate-morango",
        "name": "Tapioca de Chocolate com Morango",
        "description": "Recheio generoso de chocolate ao leite derretido com morangos frescos fatiados e um toque de creme de leite. Finalizada com raspas de chocolate.",
        "price": 2190,
        "category": "Doces",
        "image": "img/chocolate-morango.jpg",
        "tag": "Queridinha",
    },
    {
        "id": "tapioca-queijo-geleia",
        "name": "Tapioca de Queijo Coalho com Geleia de Morango",
        "description": "Queijo coalho derretido com geleia artesanal de morango. O encontro perfeito do doce com o salgado, finalizado com orégano.",
        "price": 1990,
        "category": "Doces",
        "image": "img/queijo-geleia.jpg",
        "tag": "",
    },
    {
        "id": "tapioca-banana-queijo",
        "name": "Tapioca de Banana com Queijo Coalho",
        "description": "Banana em rodelas, queijo coalho derretido e leite condensado. Doce, salgada e irresistível, do jeitinho que a gente faz na chapa.",
        "price": 1890,
        "category": "Doces",
        "image": "img/banana.jpg",
        "tag": "",
    },
    {
        "id": "suco-de-laranja",
        "name": "Suco de Laranja 500 ml",
        "description": "Suco natural de laranja espremido na hora, servido bem gelado com gelo. Sem conservantes e sem corantes.",
        "price": 990,
        "category": "Bebidas",
        "image": "img/suco-laranja.jpg",
        "tag": "",
    },
    {
        "id": "cafe-coado",
        "name": "Café Coado 300 ml",
        "description": "Café especial de torra média, passado no coador de pano e servido na xícara de cerâmica. Acompanha sachê de açúcar.",
        "price": 690,
        "category": "Bebidas",
        "image": "img/cafe.jpg",
        "tag": "",
    },
    {
        "id": "combo-casal",
        "name": "Combo Casal",
        "description": "Para dividir (ou não): 2 tapiocas (Carne de Sol + Chocolate com Morango) + 2 sucos de laranja 500 ml. Economize R$ 3,70.",
        "price": 6290,
        "category": "Combos",
        "image": "img/combo-casal.jpg",
        "tag": "Melhor valor",
    },
]

MENU_BY_ID = {p["id"]: p for p in MENU}

# Taxas de entrega por bairro (em centavos). A chave PICKUP_KEY é retirada na loja.
PICKUP_KEY = "Retirar no local"
DELIVERY_FEES = {
    "Centro": 500,
    "Jardim das Flores": 700,
    "Vila Nova": 600,
    "Bairro dos Ipês": 800,
    "Jardim Primavera": 750,
    PICKUP_KEY: 0,
}

MAX_QTY_PER_ITEM = 20
MAX_ITEMS_TOTAL = 50

# ---------------------------------------------------------------------------
# Schemas e helpers de banco
# ---------------------------------------------------------------------------

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS orders (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id        TEXT NOT NULL UNIQUE,
    customer_name    TEXT NOT NULL,
    phone            TEXT NOT NULL,
    email            TEXT,
    address          TEXT,
    neighborhood     TEXT NOT NULL,
    delivery_fee     INTEGER NOT NULL DEFAULT 0,
    subtotal         INTEGER NOT NULL,
    total            INTEGER NOT NULL,
    payment_method   TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'PENDENTE',
    payment_provider TEXT,
    payment_id       TEXT,
    pix_qr_code      TEXT,
    pix_copy_paste   TEXT,
    pix_expires_at   TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    paid_at          TEXT
);

CREATE TABLE IF NOT EXISTS order_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id    INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    product_id  TEXT NOT NULL,
    name        TEXT NOT NULL,
    unit_price  INTEGER NOT NULL,
    quantity    INTEGER NOT NULL,
    line_total  INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_status  ON orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at);
CREATE INDEX IF NOT EXISTS idx_items_order    ON order_items(order_id);
"""


def db_path() -> str:
    """Caminho absoluto do banco SQLite."""
    raw = (os.getenv("DATABASE_PATH") or "").strip()
    if not raw:
        raw = os.path.join("instance", "tapiocaria.db")
    if not os.path.isabs(raw):
        raw = os.path.join(BASE_DIR, raw)
    return raw


def init_db() -> None:
    path = db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(db_path(), timeout=15)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.execute("PRAGMA busy_timeout = 15000")
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


# ---------------------------------------------------------------------------
# Helpers gerais
# ---------------------------------------------------------------------------


def cfg(name: str, default: str = "") -> str:
    """Lê uma variável de ambiente (sempre string, sem espaços nas pontas)."""
    return (os.getenv(name) or default).strip()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def brl(cents: int | None) -> str:
    """Formata centavos como R$ 1.234,56 (pt-BR)."""
    value = (int(cents or 0)) / 100.0
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def only_digits(value: str | None) -> str:
    return re.sub(r"\D", "", str(value or ""))


def clean_text(value, max_len: int) -> str:
    text = str(value or "").replace("\x00", " ").strip()
    text = re.sub(r"\s+", " ", text)
    return text[:max_len]


def normalize_phone(raw: str | None) -> str:
    """Remove máscara e o DDI 55, se presente. Retorna DDD + número (10 ou 11 dígitos)."""
    digits = only_digits(raw)
    if digits.startswith("55") and len(digits) in (12, 13):
        digits = digits[2:]
    return digits


def format_phone(phone: str | None) -> str:
    d = only_digits(phone)
    if len(d) == 11:
        return f"({d[:2]}) {d[2:7]}-{d[7:]}"
    if len(d) == 10:
        return f"({d[:2]}) {d[2:6]}-{d[6:]}"
    return d or "—"


def split_name(full_name: str) -> tuple[str, str]:
    parts = [p for p in clean_text(full_name, 100).split(" ") if p]
    if not parts:
        return "Cliente", "Tapiocaria"
    first = parts[0][:60]
    last = " ".join(parts[1:])[:60] if len(parts) > 1 else "Cliente"
    return first, last


def store_info() -> dict:
    return {
        "name": "Tapiocaria Expresso",
        "whatsapp": only_digits(cfg("STORE_WHATSAPP", "5511991234567")) or "5511991234567",
        "address": cfg("STORE_ADDRESS", "Rua das Palmeiras, 128 — Centro, São Paulo/SP"),
        "hours": cfg("STORE_HOURS", "Terça a domingo, das 17h às 23h"),
        "instagram": cfg("STORE_INSTAGRAM", "@tapiocariaexpresso"),
    }


def public_base_url() -> str:
    """
    URL pública do site (sem barra no final).
    Prioriza PUBLIC_BASE_URL; se não existir, deriva da requisição atual.
    """
    configured = cfg("PUBLIC_BASE_URL").rstrip("/")
    if configured:
        return configured
    try:
        return url_for("index", _external=True).rstrip("/")
    except RuntimeError:
        return "http://127.0.0.1:5000"


def pix_expiration_minutes() -> int:
    try:
        minutes = int(cfg("PIX_EXPIRATION_MINUTES", "15"))
    except ValueError:
        minutes = 15
    return max(5, min(minutes, 60))


# ---------------------------------------------------------------------------
# Helpers de pedido
# ---------------------------------------------------------------------------


class ValidationError(Exception):
    """Erro de validação de dados do checkout (mensagem amigável)."""


class PaymentError(Exception):
    """Falha ao criar o pagamento no provedor (mensagem amigável)."""


def get_order_by_public_id(public_id: str):
    if not public_id:
        return None
    return get_db().execute(
        "SELECT * FROM orders WHERE public_id = ?", (str(public_id).strip(),)
    ).fetchone()


def get_order_items(order_id: int):
    return get_db().execute(
        "SELECT * FROM order_items WHERE order_id = ? ORDER BY id", (order_id,)
    ).fetchall()


def get_items_for_orders(order_ids: list[int]) -> dict[int, list]:
    """Busca os itens de vários pedidos de uma vez (evita N+1 no admin)."""
    result: dict[int, list] = defaultdict(list)
    if not order_ids:
        return result
    placeholders = ",".join("?" for _ in order_ids)
    rows = get_db().execute(
        f"SELECT * FROM order_items WHERE order_id IN ({placeholders}) ORDER BY id",
        order_ids,
    ).fetchall()
    for row in rows:
        result[row["order_id"]].append(row)
    return result


def order_to_dict(order) -> dict | None:
    if order is None:
        return None
    return dict(order)


def set_order_status(order_id: int, status: str, mark_paid: bool = False) -> None:
    now = iso(now_utc())
    db = get_db()
    if mark_paid:
        db.execute(
            "UPDATE orders SET status = ?, updated_at = ?, paid_at = COALESCE(paid_at, ?) WHERE id = ?",
            (status, now, now, order_id),
        )
    else:
        db.execute(
            "UPDATE orders SET status = ?, updated_at = ? WHERE id = ?",
            (status, now, order_id),
        )
    db.commit()


def mark_order_paid(public_id: str, provider: str, payment_id: str | None = None):
    """
    Marca o pedido como PAGO. Idempotente: chamado apenas pelos webhooks.
    Retorna o pedido (dict) ou None se não existir.
    """
    if not public_id:
        return None
    db = get_db()
    order = db.execute("SELECT * FROM orders WHERE public_id = ?", (public_id,)).fetchone()
    if order is None:
        logger.warning("Webhook %s: pedido %s não encontrado.", provider, public_id)
        return None

    now = iso(now_utc())

    if order["status"] in ALREADY_PAID:
        # Repetição do webhook: nada a mudar (só garante paid_at preenchido).
        if not order["paid_at"]:
            db.execute(
                "UPDATE orders SET paid_at = ?, updated_at = ? WHERE id = ?",
                (now, now, order["id"]),
            )
            db.commit()
        logger.info("Webhook %s: pedido %s já estava pago (%s).", provider, public_id, order["status"])
        return dict(db.execute("SELECT * FROM orders WHERE id = ?", (order["id"],)).fetchone())

    if order["status"] == ST_CANCELADO:
        logger.warning("Webhook %s: pagamento aprovado para pedido cancelado %s; marcando como PAGO.",
                       provider, public_id)

    db.execute(
        """
        UPDATE orders
           SET status = ?,
               paid_at = COALESCE(paid_at, ?),
               updated_at = ?,
               payment_provider = COALESCE(payment_provider, ?),
               payment_id = COALESCE(payment_id, ?)
         WHERE id = ?
        """,
        (ST_PAGO, now, now, provider, payment_id, order["id"]),
    )
    db.commit()
    logger.info("Pedido %s marcado como PAGO via %s.", public_id, provider)
    return dict(db.execute("SELECT * FROM orders WHERE id = ?", (order["id"],)).fetchone())


def validate_order_payload(data: dict) -> dict:
    """
    Valida o corpo do POST /api/orders e recalcula TODOS os valores no servidor.
    O cliente nunca define preços, taxa de entrega nem total.
    """
    if not isinstance(data, dict):
        raise ValidationError("Dados inválidos.")

    name = clean_text(data.get("name"), 100)
    if len(name) < 2:
        raise ValidationError("Informe seu nome completo.")

    phone = normalize_phone(data.get("phone"))
    if len(phone) not in (10, 11):
        raise ValidationError("Informe um WhatsApp válido com DDD, ex.: (11) 91234-5678.")
    if phone[:2] == "00" or phone[2] == "0":
        raise ValidationError("Informe um WhatsApp válido com DDD.")

    email = clean_text(data.get("email"), 160).lower()
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}", email):
        raise ValidationError("Informe um e-mail válido ou deixe o campo em branco.")

    neighborhood = clean_text(data.get("neighborhood"), 80)
    if neighborhood not in DELIVERY_FEES:
        raise ValidationError("Selecione um bairro de entrega válido.")

    pickup = neighborhood == PICKUP_KEY
    delivery_fee = DELIVERY_FEES[neighborhood]

    address = clean_text(data.get("address"), 250)
    if pickup:
        address = f"Retirada na loja — {store_info()['address']}"
    elif len(address) < 5:
        raise ValidationError("Informe o endereço completo com rua e número.")

    payment_method = clean_text(data.get("payment_method"), 10).lower()
    if payment_method not in ("pix", "card"):
        raise ValidationError("Escolha a forma de pagamento: Pix ou Cartão.")

    raw_items = data.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise ValidationError("Seu carrinho está vazio.")

    merged: dict[str, int] = {}
    for raw in raw_items:
        if not isinstance(raw, dict):
            raise ValidationError("Item do carrinho inválido.")
        pid = str(raw.get("id") or "").strip()
        if pid not in MENU_BY_ID:
            raise ValidationError("Um dos produtos do carrinho não está mais disponível. Atualize a página.")
        try:
            qty = int(raw.get("qty"))
        except (TypeError, ValueError):
            raise ValidationError("Quantidade inválida no carrinho.")
        if qty < 1:
            raise ValidationError("Quantidade inválida no carrinho.")
        merged[pid] = merged.get(pid, 0) + qty
        if merged[pid] > MAX_QTY_PER_ITEM:
            raise ValidationError(f"Máximo de {MAX_QTY_PER_ITEM} unidades por item.")

    if sum(merged.values()) > MAX_ITEMS_TOTAL:
        raise ValidationError(f"Máximo de {MAX_ITEMS_TOTAL} itens por pedido.")

    items = []
    subtotal = 0
    # Percorre o cardápio para manter a ordem estável, independente do cliente.
    for product in MENU:
        qty = merged.get(product["id"])
        if not qty:
            continue
        line_total = product["price"] * qty
        subtotal += line_total
        items.append(
            {
                "product": product,
                "quantity": qty,
                "unit_price": product["price"],
                "line_total": line_total,
            }
        )

    if not items:
        raise ValidationError("Seu carrinho está vazio.")

    return {
        "name": name,
        "phone": phone,
        "email": email,
        "address": address,
        "neighborhood": neighborhood,
        "pickup": pickup,
        "delivery_fee": delivery_fee,
        "subtotal": subtotal,
        "total": subtotal + delivery_fee,
        "payment_method": payment_method,
        "items": items,
    }


def create_order(validated: dict) -> int:
    """Salva o pedido como PENDENTE (e seus itens) antes de qualquer cobrança."""
    db = get_db()
    now = iso(now_utc())

    public_id = ""
    for _ in range(10):
        candidate = secrets.token_hex(5).upper()
        exists = db.execute("SELECT 1 FROM orders WHERE public_id = ?", (candidate,)).fetchone()
        if not exists:
            public_id = candidate
            break
    if not public_id:  # pragma: no cover — probabilidade desprezível
        raise RuntimeError("Não foi possível gerar o código do pedido.")

    with db:  # transação: pedido + itens juntos
        cur = db.execute(
            """
            INSERT INTO orders (
                public_id, customer_name, phone, email, address, neighborhood,
                delivery_fee, subtotal, total, payment_method, status,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                public_id,
                validated["name"],
                validated["phone"],
                validated["email"] or None,
                validated["address"],
                validated["neighborhood"],
                validated["delivery_fee"],
                validated["subtotal"],
                validated["total"],
                validated["payment_method"],
                ST_PENDENTE,
                now,
                now,
            ),
        )
        order_id = cur.lastrowid
        db.executemany(
            """
            INSERT INTO order_items (order_id, product_id, name, unit_price, quantity, line_total)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    order_id,
                    it["product"]["id"],
                    it["product"]["name"],
                    it["unit_price"],
                    it["quantity"],
                    it["line_total"],
                )
                for it in validated["items"]
            ],
        )
    return order_id


# ---------------------------------------------------------------------------
# Mercado Pago — Pix
# ---------------------------------------------------------------------------


def _mp_error_text(resp: requests.Response) -> str:
    try:
        data = resp.json()
    except ValueError:
        return f"HTTP {resp.status_code}"
    if not isinstance(data, dict):
        return f"HTTP {resp.status_code}"
    message = str(data.get("message") or "").strip()
    causes = data.get("cause") or []
    details = []
    if isinstance(causes, list):
        for cause in causes:
            if isinstance(cause, dict):
                desc = str(cause.get("description") or cause.get("code") or "").strip()
                if desc:
                    details.append(desc)
    text = message
    if details:
        text = f"{message} ({'; '.join(details)})" if message else "; ".join(details)
    return text or f"HTTP {resp.status_code}"


def _mp_create_pix(order: dict, idempotency_key: str, expires_at: datetime) -> dict:
    """
    Cria o pagamento Pix no Mercado Pago.
    Retorna o JSON do pagamento. Lança PaymentError em caso de falha.
    """
    token = cfg("MP_ACCESS_TOKEN")
    if not token:
        raise PaymentError(
            "Pagamento Pix indisponível: configure a variável MP_ACCESS_TOKEN no servidor."
        )

    first_name, last_name = split_name(order["customer_name"])
    payer_email = order.get("email") or (
        f"pedido.{str(order['public_id']).lower()}@tapiocariaexpresso.com.br"
    )
    base = public_base_url()

    # O Mercado Pago espera o offset com dois-pontos (ex.: -03:00); %z devolve -0300.
    expiration_local = expires_at.astimezone(TZ)
    expiration_str = expiration_local.strftime("%Y-%m-%dT%H:%M:%S.000%z")
    if len(expiration_str) >= 5 and expiration_str[-5] in "+-":
        expiration_str = expiration_str[:-2] + ":" + expiration_str[-2:]

    payload = {
        "transaction_amount": round(int(order["total"]) / 100.0, 2),
        "description": f"Tapiocaria Expresso — Pedido {order['public_id']}",
        "payment_method_id": "pix",
        "external_reference": order["public_id"],
        "notification_url": f"{base}/webhook/mercadopago",
        "date_of_expiration": expiration_str,
        "payer": {
            "email": payer_email,
            "first_name": first_name,
            "last_name": last_name,
        },
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "X-Idempotency-Key": idempotency_key,
    }

    try:
        resp = requests.post(f"{MP_API}/v1/payments", json=payload, headers=headers, timeout=30)
    except requests.RequestException as exc:
        logger.error("Erro de rede ao criar Pix: %s", exc)
        raise PaymentError("Não foi possível conectar ao Mercado Pago. Tente novamente em instantes.")

    if resp.status_code >= 400:
        error_text = _mp_error_text(resp)
        logger.error("Mercado Pago recusou o Pix (HTTP %s): %s", resp.status_code, error_text)
        # Alguns testes/sandboxes podem recusar date_of_expiration; tenta de novo sem o campo.
        lowered = error_text.lower()
        if "date_of_expiration" in lowered or "expiration" in lowered:
            payload.pop("date_of_expiration", None)
            headers["X-Idempotency-Key"] = f"{idempotency_key}-sem-expiracao"
            try:
                resp = requests.post(f"{MP_API}/v1/payments", json=payload, headers=headers, timeout=30)
            except requests.RequestException as exc:
                logger.error("Erro de rede ao criar Pix (retry): %s", exc)
                raise PaymentError("Não foi possível conectar ao Mercado Pago. Tente novamente em instantes.")
            if resp.status_code >= 400:
                error_text = _mp_error_text(resp)
                logger.error("Mercado Pago recusou o Pix (retry HTTP %s): %s", resp.status_code, error_text)
                raise PaymentError(f"Não foi possível gerar o Pix: {error_text}")
        else:
            raise PaymentError(f"Não foi possível gerar o Pix: {error_text}")

    try:
        data = resp.json()
    except ValueError:
        raise PaymentError("O Mercado Pago retornou uma resposta inesperada. Tente novamente.")

    tx = ((data.get("point_of_interaction") or {}).get("transaction_data") or {})
    qr_base64 = str(tx.get("qr_code_base64") or "").strip()
    copy_paste = str(tx.get("qr_code") or "").strip()
    if qr_base64.lower().startswith("data:image"):
        qr_base64 = qr_base64.split(",", 1)[-1]
    if not copy_paste and not qr_base64:
        logger.error("Mercado Pago não retornou QR Code do Pix: %s", data)
        raise PaymentError("O Mercado Pago não retornou o QR Code do Pix. Tente novamente.")

    return {
        "payment_id": str(data.get("id") or ""),
        "qr_base64": qr_base64,
        "copy_paste": copy_paste,
    }


def create_pix_for_order(order) -> dict:
    """Gera (ou regenera) o Pix de um pedido PENDENTE e persiste os dados no banco."""
    order_dict = dict(order)
    minutes = pix_expiration_minutes()
    expires_at = now_utc() + timedelta(minutes=minutes)
    idempotency_key = f"tapioca-{order_dict['public_id']}-{secrets.token_hex(6)}"

    pix = _mp_create_pix(order_dict, idempotency_key, expires_at)

    now = iso(now_utc())
    db = get_db()
    db.execute(
        """
        UPDATE orders
           SET payment_provider = 'mercadopago',
               payment_id = ?,
               pix_qr_code = ?,
               pix_copy_paste = ?,
               pix_expires_at = ?,
               updated_at = ?
         WHERE id = ? AND status = ?
        """,
        (pix["payment_id"] or None, pix["qr_base64"], pix["copy_paste"], iso(expires_at), now,
         order_dict["id"], ST_PENDENTE),
    )
    db.commit()
    return get_db().execute("SELECT * FROM orders WHERE id = ?", (order_dict["id"],)).fetchone()


def pix_payload(order) -> dict:
    """Monta a resposta JSON com os dados do Pix para o frontend."""
    expires_at = parse_iso(order["pix_expires_at"])
    expires_in = 0
    if expires_at:
        expires_in = max(0, int((expires_at - now_utc()).total_seconds()))
    return {
        "ok": True,
        "order_id": order["public_id"],
        "status": order["status"],
        "payment_method": "pix",
        "pix": {
            "qr_code_base64": order["pix_qr_code"] or "",
            "copy_paste": order["pix_copy_paste"] or "",
            "expires_at": order["pix_expires_at"],
            "expires_in": expires_in,
        },
        "tracking_url": url_for("acompanhar", public_id=order["public_id"]),
        "status_url": url_for("api_order_status", public_id=order["public_id"]),
        "success_url": url_for("sucesso", pedido=order["public_id"]),
    }


def mp_get(path: str) -> tuple[int, dict]:
    """GET autenticado na API do Mercado Pago. Retorna (status_code, json)."""
    token = cfg("MP_ACCESS_TOKEN")
    if not token:
        return 503, {"error": "missing_token"}
    try:
        resp = requests.get(
            f"{MP_API}{path}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        )
    except requests.RequestException as exc:
        logger.error("Erro de rede consultando MP %s: %s", path, exc)
        return 502, {"error": "network"}
    try:
        data = resp.json()
    except ValueError:
        data = {}
    return resp.status_code, data if isinstance(data, dict) else {}


def verify_mp_signature(req, data_id: str | None) -> bool:
    """
    Valida o header x-signature do Mercado Pago (quando MP_WEBHOOK_SECRET está configurado).
    Manifest: id:<data.id>;request-id:<x-request-id>;ts:<ts>;
    """
    secret = cfg("MP_WEBHOOK_SECRET")
    if not secret:
        return True  # validação opcional (recomendada em produção)

    signature = req.headers.get("x-signature", "")
    request_id = req.headers.get("x-request-id", "")
    parts: dict[str, str] = {}
    for chunk in signature.split(","):
        if "=" in chunk:
            key, value = chunk.split("=", 1)
            parts[key.strip()] = value.strip()
    ts = parts.get("ts")
    v1 = parts.get("v1")
    if not ts or not v1 or not data_id:
        return False

    data_id_str = str(data_id)
    if not data_id_str.isdigit():
        data_id_str = data_id_str.lower()
    manifest = f"id:{data_id_str};request-id:{request_id};ts:{ts};"
    expected = hmac.new(secret.encode("utf-8"), manifest.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, v1.lower())


def apply_mp_payment(payment: dict) -> None:
    """Confere um pagamento aprovado do MP e marca o pedido como PAGO."""
    if not isinstance(payment, dict):
        return
    status = str(payment.get("status") or "").lower()
    if status != "approved":
        logger.info("MP: pagamento %s com status %s (ignorado).", payment.get("id"), status)
        return
    ref = str(payment.get("external_reference") or "").strip()
    order = get_order_by_public_id(ref)
    if order is None:
        logger.warning("MP: pagamento %s com external_reference desconhecido (%s).", payment.get("id"), ref)
        return
    try:
        paid_cents = int(round(float(payment.get("transaction_amount") or 0) * 100))
    except (TypeError, ValueError):
        paid_cents = 0
    if paid_cents < int(order["total"]):
        logger.error(
            "MP: valor pago (%s) menor que o total do pedido %s (%s). Não será marcado como pago.",
            paid_cents, ref, order["total"],
        )
        return
    mark_order_paid(ref, "mercadopago", str(payment.get("id") or "") or None)


# ---------------------------------------------------------------------------
# Stripe — Checkout Session (cartão)
# ---------------------------------------------------------------------------


def create_stripe_checkout(order) -> str:
    """
    Cria uma Checkout Session na Stripe (valores em centavos, moeda BRL)
    e devolve a URL para redirecionar o cliente.
    """
    secret_key = cfg("STRIPE_SECRET_KEY")
    if not secret_key:
        raise PaymentError(
            "Pagamento com cartão indisponível: configure a variável STRIPE_SECRET_KEY no servidor."
        )

    stripe.api_key = secret_key
    order_dict = dict(order)
    items = get_order_items(order_dict["id"])
    base = public_base_url()

    line_items = []
    for it in items:
        line_items.append(
            {
                "price_data": {
                    "currency": "brl",
                    "product_data": {"name": str(it["name"])},
                    "unit_amount": int(it["unit_price"]),  # centavos
                },
                "quantity": int(it["quantity"]),
            }
        )
    if int(order_dict["delivery_fee"]) > 0:
        line_items.append(
            {
                "price_data": {
                    "currency": "brl",
                    "product_data": {"name": f"Taxa de entrega — {order_dict['neighborhood']}"},
                    "unit_amount": int(order_dict["delivery_fee"]),  # centavos
                },
                "quantity": 1,
            }
        )

    params = {
        "mode": "payment",
        "payment_method_types": ["card"],
        "line_items": line_items,
        "client_reference_id": order_dict["public_id"],
        "metadata": {"order_public_id": order_dict["public_id"], "order_id": str(order_dict["id"])},
        "payment_intent_data": {"metadata": {"order_public_id": order_dict["public_id"]}},
        "success_url": f"{base}/sucesso?pedido={order_dict['public_id']}&session_id={{CHECKOUT_SESSION_ID}}",
        "cancel_url": f"{base}/checkout?pedido={order_dict['public_id']}&cancelado=1",
        "locale": "pt-BR",
        # Mínimo exigido pela Stripe: 30 minutos. Usamos 35 para evitar erro de borda.
        "expires_at": int(time.time()) + 35 * 60,
    }
    if order_dict.get("email"):
        params["customer_email"] = order_dict["email"]

    try:
        checkout_session = stripe.checkout.Session.create(**params)
    except stripe.StripeError as exc:
        user_message = getattr(exc, "user_message", None) or "Não foi possível iniciar o pagamento com cartão."
        logger.error("Stripe recusou a criação da sessão: %s", exc)
        raise PaymentError(f"Pagamento com cartão indisponível no momento: {user_message}")
    except Exception as exc:  # rede, timeout etc.
        logger.exception("Erro inesperado ao criar sessão Stripe: %s", exc)
        raise PaymentError("Não foi possível conectar ao Stripe. Tente novamente em instantes.")

    if not getattr(checkout_session, "url", None):
        logger.error("Stripe não retornou URL da sessão: %s", checkout_session)
        raise PaymentError("O Stripe não retornou o link de pagamento. Tente novamente.")

    now = iso(now_utc())
    db = get_db()
    db.execute(
        """
        UPDATE orders
           SET payment_provider = 'stripe', payment_id = ?, updated_at = ?
         WHERE id = ? AND status = ?
        """,
        (str(checkout_session.id), now, order_dict["id"], ST_PENDENTE),
    )
    db.commit()
    return str(checkout_session.url)


# ---------------------------------------------------------------------------
# Aplicação Flask
# ---------------------------------------------------------------------------

app = Flask(__name__, static_folder="static", template_folder="templates")
app.config.update(
    DATABASE_PATH=db_path(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=cfg("PUBLIC_BASE_URL").startswith("https://"),
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=256 * 1024,  # 256 KB é mais que suficiente para JSONs do checkout
    JSON_SORT_KEYS=False,
)
app.secret_key = cfg("SECRET_KEY") or secrets.token_hex(32)
if not cfg("SECRET_KEY"):
    logger.warning("SECRET_KEY não configurada: usando chave aleatória temporária (sessões caem ao reiniciar).")

if cfg("TRUST_PROXY", "1") == "1":
    # Render (e a maioria dos proxies reversos) envia X-Forwarded-*.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

app.teardown_appcontext(close_db)

# Inicializa o banco já na importação (gunicorn / flask run / python app.py).
with app.app_context():
    init_db()

# Rate limits simples em memória (suficiente para uma loja pequena).
_ORDER_ATTEMPTS: dict[str, list[float]] = defaultdict(list)
_LOGIN_ATTEMPTS: dict[str, list[float]] = defaultdict(list)


def rate_limited(bucket: dict[str, list[float]], key: str, limit: int, window: int) -> bool:
    """Retorna True se o limite de tentativas foi excedido na janela informada."""
    now = time.time()
    recent = [t for t in bucket.get(key, []) if now - t < window]
    if len(recent) >= limit:
        bucket[key] = recent
        return True
    recent.append(now)
    bucket[key] = recent
    # Limpeza oportunista para o dicionário não crescer indefinidamente.
    if len(bucket) > 5000:
        for k in list(bucket.keys())[:1000]:
            bucket.pop(k, None)
    return False


# ---------------------------------------------------------------------------
# Filtros e contexto de templates
# ---------------------------------------------------------------------------


@app.template_filter("brl")
def _filter_brl(cents) -> str:
    return brl(cents)


@app.template_filter("dtbr")
def _filter_dtbr(value, fmt: str = "%d/%m/%Y às %H:%M") -> str:
    dt = parse_iso(value)
    if not dt:
        return "—"
    return dt.astimezone(TZ).strftime(fmt)


@app.template_filter("phonebr")
def _filter_phonebr(value) -> str:
    return format_phone(value)


def menu_for_js() -> list[dict]:
    return [
        {
            "id": p["id"],
            "name": p["name"],
            "price": p["price"],
            "category": p["category"],
            "image": url_for("static", filename=p["image"]),
        }
        for p in MENU
    ]


@app.context_processor
def inject_globals():
    return {
        "store": store_info(),
        "current_year": datetime.now(TZ).year,
        "menu_json": menu_for_js(),
        "pix_minutes": pix_expiration_minutes(),
        "pix_available": bool(cfg("MP_ACCESS_TOKEN")),
        "card_available": bool(cfg("STRIPE_SECRET_KEY")),
        "order_js": None,
        "hide_fab": False,
        "status_labels": STATUS_LABELS,
        "status_badges": STATUS_BADGES,
        "pickup_key": PICKUP_KEY,
        "admin_logged": bool(session.get("admin")),
        "csrf_token": csrf_token,
    }


def csrf_token() -> str:
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(24)
        session["_csrf"] = token
    return token


def csrf_ok() -> bool:
    sent = request.form.get("csrf_token", "")
    expected = session.get("_csrf", "")
    return bool(sent and expected) and hmac.compare_digest(sent, expected)


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin"):
            flash("Faça login para acessar o painel.", "error")
            return redirect(url_for("admin"))
        return view(*args, **kwargs)

    return wrapped


@app.after_request
def add_headers(resp):
    # Respostas dinâmicas nunca devem ser cacheadas (status de pedido muda).
    if request.path.startswith("/api/") or request.path.startswith("/admin") or request.path.startswith("/webhook"):
        resp.headers["Cache-Control"] = "no-store"
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")

    # Política de segurança de conteúdo: apenas scripts/estilos próprios e fontes do Google.
    if not request.path.startswith("/static/"):
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "img-src 'self' data: https://*.stripe.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "script-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; "
            "frame-src https://checkout.stripe.com https://*.stripe.com; "
            "base-uri 'self'; form-action 'self' https://checkout.stripe.com",
        )
    return resp


# ---------------------------------------------------------------------------
# Páginas públicas
# ---------------------------------------------------------------------------


@app.get("/")
def index():
    sections = []
    for category in CATEGORIES:
        products = [p for p in MENU if p["category"] == category]
        if products:
            sections.append({"category": category, "products": products})
    featured = next((p for p in MENU if p["id"] == "tapioca-carne-de-sol"), MENU[0])
    return render_template("index.html", sections=sections, featured=featured, delivery_fees=DELIVERY_FEES)


@app.get("/checkout")
def checkout():
    neighborhoods = [{"name": name, "fee": fee} for name, fee in DELIVERY_FEES.items()]
    canceled = request.args.get("cancelado") == "1"
    return render_template(
        "checkout.html",
        neighborhoods=neighborhoods,
        canceled=canceled,
        delivery_fees=DELIVERY_FEES,
    )


@app.post("/api/orders")
def api_create_order():
    """
    Cria o pedido (PENDENTE) e inicia o pagamento escolhido:
      * pix  -> retorna QR Code + copia e cola + expiração
      * card -> retorna a URL da Stripe Checkout Session
    """
    ip = request.remote_addr or "unknown"
    if rate_limited(_ORDER_ATTEMPTS, ip, limit=30, window=600):
        return jsonify({"ok": False, "error": "Muitas tentativas de pedido. Aguarde alguns minutos."}), 429

    data = request.get_json(silent=True)
    try:
        validated = validate_order_payload(data if isinstance(data, dict) else {})
    except ValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    try:
        order_id = create_order(validated)
    except sqlite3.Error as exc:
        logger.exception("Erro ao salvar pedido: %s", exc)
        return jsonify({"ok": False, "error": "Não foi possível salvar seu pedido. Tente novamente."}), 500

    order = get_db().execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()

    try:
        if validated["payment_method"] == "pix":
            updated = create_pix_for_order(order)
            return jsonify(pix_payload(updated))
        checkout_url = create_stripe_checkout(order)
        return jsonify(
            {
                "ok": True,
                "order_id": order["public_id"],
                "status": order["status"],
                "payment_method": "card",
                "checkout_url": checkout_url,
                "tracking_url": url_for("acompanhar", public_id=order["public_id"]),
                "status_url": url_for("api_order_status", public_id=order["public_id"]),
                "success_url": url_for("sucesso", pedido=order["public_id"]),
            }
        )
    except PaymentError as exc:
        logger.warning("Falha ao iniciar pagamento do pedido %s: %s", order["public_id"], exc)
        # O pedido permanece PENDENTE (nunca é marcado como pago sem webhook).
        return jsonify(
            {
                "ok": False,
                "error": str(exc),
                "order_id": order["public_id"],
                "tracking_url": url_for("acompanhar", public_id=order["public_id"]),
            }
        ), 502
    except Exception as exc:  # pragma: no cover — salvaguarda
        logger.exception("Erro inesperado ao iniciar pagamento: %s", exc)
        return jsonify(
            {
                "ok": False,
                "error": "Não foi possível iniciar o pagamento. Tente novamente em instantes.",
                "order_id": order["public_id"],
            }
        ), 500


@app.post("/api/orders/<public_id>/pix")
def api_regenerate_pix(public_id: str):
    """Gera um novo QR Code Pix para um pedido PENDENTE (ex.: após expirar os 15 minutos)."""
    ip = request.remote_addr or "unknown"
    if rate_limited(_ORDER_ATTEMPTS, ip, limit=40, window=600):
        return jsonify({"ok": False, "error": "Muitas tentativas. Aguarde alguns minutos."}), 429

    order = get_order_by_public_id(public_id)
    if order is None:
        return jsonify({"ok": False, "error": "Pedido não encontrado."}), 404
    if order["payment_method"] != "pix":
        return jsonify({"ok": False, "error": "Este pedido não é um pagamento Pix."}), 400
    if order["status"] in ALREADY_PAID:
        # Já foi pago (webhook chegou): devolve o estado atual para o frontend redirecionar.
        return jsonify({"ok": True, "order_id": order["public_id"], "status": order["status"],
                        "already_paid": True,
                        "success_url": url_for("sucesso", pedido=order["public_id"])})
    if order["status"] != ST_PENDENTE:
        return jsonify({"ok": False, "error": "Este pedido não está mais aguardando pagamento."}), 409

    try:
        updated = create_pix_for_order(order)
    except PaymentError as exc:
        logger.warning("Falha ao regenerar Pix do pedido %s: %s", public_id, exc)
        return jsonify({"ok": False, "error": str(exc)}), 502
    return jsonify(pix_payload(updated))


@app.get("/api/orders/<public_id>/status")
def api_order_status(public_id: str):
    """Endpoint público (com código aleatório) para polling do status do pedido."""
    order = get_order_by_public_id(public_id)
    if order is None:
        return jsonify({"ok": False, "error": "Pedido não encontrado."}), 404

    payload = {
        "ok": True,
        "order_id": order["public_id"],
        "status": order["status"],
        "status_label": STATUS_LABELS.get(order["status"], order["status"]),
        "paid": order["paid_at"] is not None,
        "tracking_url": url_for("acompanhar", public_id=order["public_id"]),
        "success_url": url_for("sucesso", pedido=order["public_id"]),
    }
    if order["status"] == ST_PENDENTE:
        expires_at = parse_iso(order["pix_expires_at"])
        if expires_at and order["payment_method"] == "pix":
            payload["pix_expires_in"] = max(0, int((expires_at - now_utc()).total_seconds()))
    return jsonify(payload)


def build_tracking_steps(order) -> list[dict]:
    """Monta a linha do tempo do pedido (Recebido > Preparando > Saiu para entrega > Entregue)."""
    pickup = order["neighborhood"] == PICKUP_KEY
    definitions = [
        (ST_PAGO, "Pedido recebido", "Pagamento confirmado e pedido enviado para a cozinha."),
        (ST_PREPARANDO, "Preparando", "Nossa equipe está preparando sua tapioca na hora."),
        (
            ST_SAIU,
            "Pronto para retirada" if pickup else "Saiu para entrega",
            "Seu pedido está quentinho esperando por você no balcão." if pickup
            else "Seu pedido saiu da loja e está a caminho do seu endereço.",
        ),
        (ST_ENTREGUE, "Entregue", "Bom apetite! Esperamos que você ame cada pedaço."),
    ]
    order_index = {ST_PAGO: 0, ST_PREPARANDO: 1, ST_SAIU: 2, ST_ENTREGUE: 3}.get(order["status"], -1)
    steps = []
    for idx, (key, label, desc) in enumerate(definitions):
        state = "pending"
        if order_index >= 0:
            if idx < order_index:
                state = "done"
            elif idx == order_index:
                state = "current" if order["status"] != ST_ENTREGUE else "done"
        steps.append({"key": key, "label": label, "desc": desc, "state": state,
                      "is_current": idx == order_index and order["status"] != ST_ENTREGUE})
    return steps


def whatsapp_order_summary(order, items) -> dict:
    """Resumo do pedido para a mensagem do WhatsApp (também usado no botão flutuante)."""
    lines = []
    for it in items:
        lines.append(f"{it['quantity']}x {it['name']} — {brl(it['line_total'])}")
    total_line = f"Total: {brl(order['total'])}"
    method = "Pix" if order["payment_method"] == "pix" else "Cartão de crédito"
    return {
        "code": order["public_id"],
        "items": lines,
        "total": total_line,
        "payment": method,
        "status": STATUS_LABELS.get(order["status"], order["status"]),
        "tracking_url": f"{public_base_url()}/pedido/{order['public_id']}",
    }


@app.get("/sucesso")
def sucesso():
    public_id = (request.args.get("pedido") or "").strip()
    order = get_order_by_public_id(public_id)
    if order is None:
        return render_template("sucesso.html", order=None, items=[], order_js=None), 404

    items = get_order_items(order["id"])
    steps = build_tracking_steps(order)
    order_dict = dict(order)
    order_js = {
        "code": order_dict["public_id"],
        "status": order_dict["status"],
        "status_url": url_for("api_order_status", public_id=order_dict["public_id"]),
        "tracking_url": url_for("acompanhar", public_id=order_dict["public_id"]),
        "wa": whatsapp_order_summary(order_dict, items),
    }
    return render_template("sucesso.html", order=order, items=items, steps=steps, order_js=order_js)


@app.get("/pedido/<public_id>")
def acompanhar(public_id: str):
    order = get_order_by_public_id(public_id)
    if order is None:
        return render_template(
            "acompanhar.html", order=None, items=[], steps=[], order_js=None
        ), 404

    items = get_order_items(order["id"])
    steps = build_tracking_steps(order)
    order_dict = dict(order)
    first_name = (order_dict["customer_name"].split() or ["Cliente"])[0]
    order_js = {
        "code": order_dict["public_id"],
        "status": order_dict["status"],
        "status_url": url_for("api_order_status", public_id=order_dict["public_id"]),
        "tracking_url": url_for("acompanhar", public_id=order_dict["public_id"]),
        "wa": whatsapp_order_summary(order_dict, items),
    }
    return render_template(
        "acompanhar.html",
        order=order,
        items=items,
        steps=steps,
        order_js=order_js,
        first_name=first_name,
    )


@app.get("/healthz")
def healthz():
    return jsonify({"ok": True, "service": "tapiocaria-expresso"})


# ---------------------------------------------------------------------------
# Webhooks
# ---------------------------------------------------------------------------


@app.route("/webhook/mercadopago", methods=["GET", "POST"])
def webhook_mercadopago():
    """
    Notificações do Mercado Pago.
    Sempre consultamos o pagamento na API antes de confiar no conteúdo do aviso.
    """
    if request.method == "GET":
        return jsonify({"ok": True, "service": "tapiocaria-expresso"})

    raw = request.get_data(cache=True)
    try:
        payload = json.loads(raw.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    data_id = request.args.get("data.id") or (payload.get("data") or {}).get("id") or request.args.get("id")
    topic = (
        request.args.get("type")
        or request.args.get("topic")
        or payload.get("type")
        or payload.get("action")
        or ""
    )
    topic = str(topic).strip().lower()
    data_id = str(data_id).strip() if data_id is not None else ""

    # Validação opcional da assinatura secreta (recomendada em produção).
    if cfg("MP_WEBHOOK_SECRET") and not verify_mp_signature(request, data_id):
        logger.warning("Webhook MP rejeitado: assinatura inválida.")
        return jsonify({"ok": False, "error": "invalid_signature"}), 401

    if not data_id:
        return jsonify({"ok": True, "ignored": True})

    try:
        if topic.startswith("merchant_order"):
            status_code, merchant_order = mp_get(f"/merchant_orders/{data_id}")
            if status_code == 502:
                return jsonify({"ok": False, "error": "mercadopago_unavailable"}), 502
            if status_code >= 400:
                logger.warning("MP merchant_order %s retornou HTTP %s.", data_id, status_code)
                return jsonify({"ok": True, "ignored": True})
            for payment_info in merchant_order.get("payments") or []:
                if not isinstance(payment_info, dict):
                    continue
                if str(payment_info.get("status") or "").lower() != "approved":
                    continue
                pay_id = payment_info.get("id")
                if not pay_id:
                    continue
                code, payment = mp_get(f"/v1/payments/{pay_id}")
                if code == 502:
                    return jsonify({"ok": False, "error": "mercadopago_unavailable"}), 502
                if code < 400:
                    apply_mp_payment(payment)
            return jsonify({"ok": True})

        if topic.startswith("payment") or (not topic and data_id):
            status_code, payment = mp_get(f"/v1/payments/{data_id}")
            if status_code == 502:
                return jsonify({"ok": False, "error": "mercadopago_unavailable"}), 502
            if status_code >= 400:
                logger.warning("MP payment %s retornou HTTP %s.", data_id, status_code)
                return jsonify({"ok": True, "ignored": True})
            apply_mp_payment(payment)
            return jsonify({"ok": True})
    except Exception as exc:  # pragma: no cover — nunca derrube o webhook
        logger.exception("Erro inesperado no webhook MP: %s", exc)
        return jsonify({"ok": False, "error": "internal_error"}), 500

    return jsonify({"ok": True, "ignored": True})


@app.post("/webhook/stripe")
def webhook_stripe():
    """
    Webhook da Stripe. Valida a assinatura (Stripe-Signature) com STRIPE_WEBHOOK_SECRET
    e marca o pedido como PAGO em checkout.session.completed (payment_status = paid).
    """
    secret = cfg("STRIPE_WEBHOOK_SECRET")
    if not secret:
        logger.error("STRIPE_WEBHOOK_SECRET não configurado: webhook Stripe não pode ser validado.")
        return jsonify({"ok": False, "error": "webhook_not_configured"}), 503

    payload = request.get_data(cache=True)
    sig_header = request.headers.get("Stripe-Signature", "")
    if not sig_header:
        return jsonify({"ok": False, "error": "missing_signature"}), 400

    try:
        event = stripe.Webhook.construct_event(payload=payload, sig_header=sig_header, secret=secret)
    except Exception as exc:
        # Inclui ValueError (payload inválido) e stripe.SignatureVerificationError.
        logger.warning("Webhook Stripe rejeitado (assinatura/payload inválido): %s", exc)
        return jsonify({"ok": False, "error": "invalid_signature"}), 400

    # Dependendo da versão do SDK, construct_event devolve dict ou stripe.Event
    # (StripeObject, que não implementa .get()). Normalizamos para dict puro.
    if hasattr(event, "to_dict"):
        event = event.to_dict()
    elif not isinstance(event, dict):
        event = json.loads(payload.decode("utf-8"))

    event_type = str(event.get("type") or "")
    obj = (event.get("data") or {}).get("object") or {}

    try:
        if event_type in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
            # A sessão só confirma o pagamento quando payment_status == "paid".
            if str(obj.get("payment_status") or "").lower() != "paid":
                logger.info("Stripe %s sem pagamento confirmado ainda (payment_status=%s).",
                            event_type, obj.get("payment_status"))
                return jsonify({"ok": True, "ignored": "payment_not_paid"})

            ref = str(obj.get("client_reference_id") or "").strip()
            metadata = obj.get("metadata") or {}
            if not ref:
                ref = str(metadata.get("order_public_id") or "").strip()
            order = get_order_by_public_id(ref)
            if order is None:
                logger.warning("Stripe %s: pedido não encontrado (%s).", event_type, ref)
                return jsonify({"ok": True, "ignored": "order_not_found"})

            try:
                amount_total = int(obj.get("amount_total") or 0)
            except (TypeError, ValueError):
                amount_total = 0
            if amount_total < int(order["total"]):
                logger.error(
                    "Stripe: valor pago (%s) menor que o total do pedido %s (%s).",
                    amount_total, ref, order["total"],
                )
                return jsonify({"ok": True, "ignored": "amount_mismatch"})

            mark_order_paid(ref, "stripe", str(obj.get("payment_intent") or obj.get("id") or "") or None)
            return jsonify({"ok": True})

        if event_type == "payment_intent.succeeded":
            metadata = obj.get("metadata") or {}
            ref = str(metadata.get("order_public_id") or "").strip()
            order = get_order_by_public_id(ref)
            if order is None:
                return jsonify({"ok": True, "ignored": "order_not_found"})
            try:
                amount_received = int(obj.get("amount_received") or obj.get("amount") or 0)
            except (TypeError, ValueError):
                amount_received = 0
            if amount_received >= int(order["total"]):
                mark_order_paid(ref, "stripe", str(obj.get("id") or "") or None)
            else:
                logger.error("Stripe payment_intent %s: valor recebido menor que o total do pedido %s.",
                             obj.get("id"), ref)
            return jsonify({"ok": True})

        if event_type == "checkout.session.async_payment_failed":
            logger.warning("Stripe: pagamento assíncrono falhou na sessão %s.", obj.get("id"))
            return jsonify({"ok": True, "ignored": "payment_failed"})

    except Exception as exc:  # pragma: no cover — Stripe reenvia se devolvermos 5xx
        logger.exception("Erro inesperado no webhook Stripe: %s", exc)
        return jsonify({"ok": False, "error": "internal_error"}), 500

    return jsonify({"ok": True, "ignored": "unhandled_event"})


# ---------------------------------------------------------------------------
# Painel administrativo (/admin)
# ---------------------------------------------------------------------------


@app.get("/admin")
def admin():
    if not session.get("admin"):
        return render_template(
            "admin.html",
            logged_in=False,
            admin_configured=bool(cfg("ADMIN_PASSWORD")),
            hide_fab=True,
        )

    filtro = (request.args.get("filtro") or "pagos").strip().lower()
    if filtro not in ("pagos", "pendentes", "cancelados", "todos"):
        filtro = "pagos"

    db = get_db()
    where = ""
    params: list = []
    if filtro == "pagos":
        where = f"WHERE status IN ({','.join('?' for _ in PAID_GROUP)})"
        params = list(PAID_GROUP)
    elif filtro == "pendentes":
        where = "WHERE status = ?"
        params = [ST_PENDENTE]
    elif filtro == "cancelados":
        where = "WHERE status = ?"
        params = [ST_CANCELADO]

    orders = db.execute(
        f"SELECT * FROM orders {where} ORDER BY datetime(created_at) DESC, id DESC LIMIT 200",
        params,
    ).fetchall()
    items_by_order = get_items_for_orders([o["id"] for o in orders])

    order_cards = []
    for o in orders:
        d = dict(o)
        d["items"] = items_by_order.get(o["id"], [])
        d["wa_link"] = f"https://wa.me/55{only_digits(o['phone'])}"
        order_cards.append(d)

    # Contadores para as abas.
    counts = {"todos": 0, "pagos": 0, "pendentes": 0, "cancelados": 0}
    for row in db.execute("SELECT status, COUNT(*) AS n FROM orders GROUP BY status").fetchall():
        counts["todos"] += row["n"]
        if row["status"] in PAID_GROUP:
            counts["pagos"] += row["n"]
        if row["status"] == ST_PENDENTE:
            counts["pendentes"] += row["n"]
        if row["status"] == ST_CANCELADO:
            counts["cancelados"] += row["n"]

    # Estatísticas do dia (horário de São Paulo).
    day_start = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    day_start_iso = iso(day_start.astimezone(timezone.utc))
    revenue_row = db.execute(
        f"""
        SELECT COALESCE(SUM(total), 0) AS revenue, COUNT(*) AS n
          FROM orders
         WHERE paid_at IS NOT NULL AND paid_at >= ? AND status IN ({','.join('?' for _ in PAID_GROUP)})
        """,
        [day_start_iso, *PAID_GROUP],
    ).fetchone()
    in_progress = db.execute(
        f"SELECT COUNT(*) AS n FROM orders WHERE status IN (?, ?, ?)", (ST_PAGO, ST_PREPARANDO, ST_SAIU)
    ).fetchone()["n"]

    return render_template(
        "admin.html",
        logged_in=True,
        orders=order_cards,
        filtro=filtro,
        counts=counts,
        admin_statuses=ADMIN_STATUSES,
        stats={
            "revenue_today": revenue_row["revenue"] or 0,
            "paid_today": revenue_row["n"] or 0,
            "in_progress": in_progress,
            "pending": counts["pendentes"],
        },
        hide_fab=True,
    )


@app.post("/admin/login")
def admin_login():
    if not csrf_ok():
        abort(400)

    ip = request.remote_addr or "unknown"
    if rate_limited(_LOGIN_ATTEMPTS, ip, limit=10, window=300):
        flash("Muitas tentativas de login. Aguarde alguns minutos e tente novamente.", "error")
        return redirect(url_for("admin"))

    expected = cfg("ADMIN_PASSWORD")
    submitted = request.form.get("password", "")
    if expected and hmac.compare_digest(submitted.encode("utf-8"), expected.encode("utf-8")):
        _LOGIN_ATTEMPTS.pop(ip, None)
        session.clear()
        session["admin"] = True
        session["_csrf"] = secrets.token_urlsafe(24)
        session.permanent = True
        return redirect(url_for("admin"))

    if not expected:
        flash("ADMIN_PASSWORD não está configurada no servidor. Defina a variável de ambiente para acessar o painel.", "error")
    else:
        flash("Senha incorreta. Tente novamente.", "error")
    return redirect(url_for("admin"))


@app.post("/admin/logout")
def admin_logout():
    if not csrf_ok():
        abort(400)
    session.clear()
    flash("Você saiu do painel.", "success")
    return redirect(url_for("admin"))


@app.post("/admin/pedidos/<int:order_id>/status")
@admin_required
def admin_update_status(order_id: int):
    if not csrf_ok():
        abort(400)

    db = get_db()
    order = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if order is None:
        abort(404)

    new_status = (request.form.get("status") or "").strip().upper()
    return_filter = (request.form.get("filtro") or "pagos").strip().lower()
    if return_filter not in ("pagos", "pendentes", "cancelados", "todos"):
        return_filter = "todos"

    if new_status not in ADMIN_STATUSES:
        flash("Status inválido.", "error")
    elif order["status"] == ST_PENDENTE and new_status != ST_CANCELADO:
        flash(
            "Este pedido ainda aguarda o pagamento. O status só muda para PAGO automaticamente "
            "após a confirmação do webhook do Mercado Pago ou da Stripe.",
            "error",
        )
    elif order["status"] == new_status:
        flash(f"O pedido {order['public_id']} já está com o status “{STATUS_LABELS[new_status]}”.", "success")
    else:
        set_order_status(order["id"], new_status)
        flash(
            f"Pedido {order['public_id']} atualizado para “{STATUS_LABELS[new_status]}”.",
            "success",
        )

    return redirect(url_for("admin", filtro=return_filter) + f"#pedido-{order['public_id']}")


# ---------------------------------------------------------------------------
# Erros
# ---------------------------------------------------------------------------


@app.errorhandler(404)
def not_found(_err):
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "Recurso não encontrado."}), 404
    return render_template("erro.html", code=404, title="Página não encontrada",
                           message="O link que você abriu não existe ou foi movido."), 404


@app.errorhandler(405)
def method_not_allowed(_err):
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "Método não permitido."}), 405
    return render_template("erro.html", code=405, title="Método não permitido",
                           message="Essa ação não pode ser feita por aqui."), 405


@app.errorhandler(500)
def internal_error(_err):
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "Erro interno. Tente novamente."}), 500
    return render_template("erro.html", code=500, title="Algo deu errado",
                           message="Tivemos um problema inesperado. Tente novamente em instantes."), 500


# ---------------------------------------------------------------------------
# Execução local
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0") == "1"
    logger.info("Tapiocaria Expresso rodando em http://127.0.0.1:%s", port)
    app.run(host="0.0.0.0", port=port, debug=debug)
