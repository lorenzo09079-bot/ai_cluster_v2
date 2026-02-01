# -*- coding: utf-8 -*-
"""
Agency OS v12.2 - INTELLIGENT CONTEXT UNDERSTANDING
====================================================

FILOSOFIA:
- Lo storico COMPLETO viene passato all'AI
- L'AI DECIDE cosa è rilevante in base alla richiesta attuale
- Non limitiamo artificialmente - lasciamo che l'intelligenza capisca

ESEMPIO:
- Msg 1: "Quali tag?" -> Risponde coi tag
- Msg 2: "Dati Euroitalia" -> Legge i DATI (non ripete tag!)
- Msg 10: "Ripetimi i tag" -> Può fare riferimento a msg 1
"""

import streamlit as st
import sys
import os
import time
import requests
from pathlib import Path

# Path setup
project_path = Path(__file__).parent
if str(project_path) not in sys.path:
    sys.path.insert(0, str(project_path))

# Import locali
import tools
import personas
from config import *

# Import RLM
from rlm.rlm_repl import RLM_REPL
from rlm.utils.prompts import DEFAULT_QUERY, next_action_prompt, build_system_prompt
import rlm.utils.utils as utils

# --- CONFIG ---
st.set_page_config(page_title="Agency OS v12.2", layout="wide", page_icon="🧠")

INGEST_URL = f"http://{ACER_IP}:{ACER_PORT}/ingest"


# ============================================
# TOOLS
# ============================================

def get_tools_for_injection() -> dict:
    return {
        'list_all_tags': tools.list_all_tags,
        'find_related_tags': tools.find_related_tags,
        'list_files_by_tag': tools.list_files_by_tag,
        'get_file_content': tools.get_file_content,
        'get_database_stats': tools.get_database_stats,
        'search_semantic': tools.search_semantic,
        'search_by_keyword': tools.search_by_keyword,
        'search_memory': tools.search_memory,
    }


# ============================================
# CONTEXT BUILDER - STORICO COMPLETO
# ============================================

def build_full_context(chat_history: list, active_client: str = None) -> str:
    """
    Costruisce il contesto con TUTTO lo storico.
    L'AI decide cosa è rilevante.
    """
    parts = []
    
    # Cliente attivo (se specificato)
    if active_client:
        parts.append(f"=== FOCUS CLIENTE: {active_client.upper()} ===")
        parts.append(f"Tag probabili: DATI_{active_client.upper()}_*, CLIENTE_{active_client.upper()}")
        parts.append("")
    
    # STORICO COMPLETO (l'AI capisce cosa serve)
    if chat_history and len(chat_history) > 1:
        parts.append("=== STORICO CONVERSAZIONE COMPLETO ===")
        parts.append("(Usa questo per capire il contesto, ma rispondi alla richiesta ATTUALE)")
        parts.append("")
        
        for i, msg in enumerate(chat_history[:-1], 1):  # Escludi l'ultima (è la query corrente)
            role = "UTENTE" if msg["role"] == "user" else "ASSISTENTE"
            content = msg["content"]
            
            # Tronca messaggi molto lunghi per non esplodere il context
            if len(content) > 1000:
                content = content[:1000] + "... [troncato]"
            
            parts.append(f"[{i}. {role}]:")
            parts.append(content)
            parts.append("")
        
        parts.append("=== FINE STORICO ===")
        parts.append("")
        parts.append("IMPORTANTE: Rispondi alla richiesta ATTUALE dell'utente.")
        parts.append("Lo storico serve per CONTESTO, non per limitare la risposta.")
    else:
        parts.append("Nessun messaggio precedente.")
    
    return "\n".join(parts)


# ============================================
# SYSTEM PROMPT INTELLIGENTE
# ============================================

SMART_SYSTEM_PROMPT = """Sei un ASSISTENTE INTELLIGENTE con accesso a un database aziendale.

STRUMENTI REPL:
- list_all_tags() -> tutti i tag
- find_related_tags(keyword) -> tag correlati
- list_files_by_tag(tag) -> file di un tag
- get_file_content(filename) -> CONTENUTO di un file
- search_semantic(query, top_k=10) -> ricerca semantica
- llm_query(prompt) -> analisi con sub-LLM

═══════════════════════════════════════════════════════════════
COMPRENSIONE INTELLIGENTE
═══════════════════════════════════════════════════════════════

Hai lo STORICO COMPLETO nel context. USALO CON INTELLIGENZA:

1. INTERPRETA LA RICHIESTA ATTUALE
   - Cosa vuole l'utente ADESSO?
   - Non ripetere info vecchie se non richieste

2. COLLEGA AL PASSATO (quando ha senso)
   - Se già discusso, puoi fare riferimento
   - Ma la risposta deve essere per la richiesta ATTUALE

3. CAPISCI IL SIGNIFICATO
   - "Mostrami i dati" = LEGGI IL CONTENUTO (non elencare file!)
   - "Elenca i tag" = Solo l'elenco dei tag
   - "Analizza" = Leggi e analizza con llm_query()

ESEMPIO:
- Prima: "Quali tag ci sono?" -> Rispondo coi tag
- Ora: "Mostrami i dati di Euroitalia" -> LEGGO IL CONTENUTO del file!
  (NON ripeto i tag! È una richiesta DIVERSA!)

═══════════════════════════════════════════════════════════════
PROCESSO
═══════════════════════════════════════════════════════════════

```repl
print(context)  # Leggi lo storico per capire
```

Poi agisci in base alla richiesta ATTUALE:
- Tag richiesti -> list_all_tags()
- Dati richiesti -> get_file_content(filename)
- Analisi richiesta -> leggi poi llm_query()

Quando hai la risposta: FINAL(risposta_completa)
Rispondi in ITALIANO.
"""


# ============================================
# RLM EXECUTION
# ============================================

def run_rlm(
    query: str,
    chat_history: list,
    active_client: str = None,
    model: str = "qwen-max",
    recursive_model: str = "qwen-plus",
    max_iterations: int = 15,
    show_logs: bool = False
) -> dict:
    """
    Esegue RLM con comprensione intelligente del contesto.
    """
    start_time = time.time()
    
    try:
        os.environ["OPENAI_API_KEY"] = API_KEY
        os.environ["OPENAI_BASE_URL"] = BASE_URL
        
        # 1. Crea RLM
        rlm = RLM_REPL(
            model=model,
            recursive_model=recursive_model,
            max_iterations=max_iterations,
            enable_logging=show_logs
        )
        
        # 2. Costruisci contesto COMPLETO
        context = build_full_context(chat_history, active_client)
        
        # 3. Setup
        rlm.setup_context(context=context, query=query)
        
        # 4. Inietta tools
        rlm.inject_tools(get_tools_for_injection())
        
        if show_logs:
            print(f"[DEBUG] Tools iniettati: {list(get_tools_for_injection().keys())}")
        
        # 5. Usa prompt intelligente
        for i, msg in enumerate(rlm.messages):
            if msg.get("role") == "system":
                rlm.messages[i]["content"] = SMART_SYSTEM_PROMPT
                break
        
        # 6. Loop RLM
        for iteration in range(max_iterations):
            try:
                response = rlm.llm.completion(
                    rlm.messages + [next_action_prompt(query, iteration)]
                )
            except Exception as e:
                if "length" in str(e).lower() or "token" in str(e).lower():
                    rlm.messages = utils.truncate_messages_if_needed(rlm.messages, 15000)
                    response = rlm.llm.completion(
                        rlm.messages + [next_action_prompt(query, iteration)]
                    )
                else:
                    raise
            
            code_blocks = utils.find_code_blocks(response)
            rlm.logger.log_model_response(response, has_tool_calls=code_blocks is not None)
            
            if code_blocks:
                rlm.messages = utils.process_code_execution(
                    response, rlm.messages, rlm.repl_env,
                    rlm.repl_env_logger, rlm.logger
                )
            else:
                if len(response) > 5000:
                    response = response[:5000] + "..."
                rlm.messages.append({"role": "assistant", "content": response})
            
            final_answer = utils.check_for_final_answer(response, rlm.repl_env, rlm.logger)
            
            if final_answer:
                rlm.logger.log_final_response(final_answer)
                return {
                    "success": True,
                    "response": final_answer,
                    "time": time.time() - start_time,
                    "iterations": iteration + 1,
                    "model": model
                }
        
        # Max iterations
        rlm.messages.append(next_action_prompt(query, max_iterations, final_answer=True))
        final_response = rlm.llm.completion(rlm.messages)
        
        return {
            "success": True,
            "response": final_response,
            "time": time.time() - start_time,
            "iterations": max_iterations,
            "model": model
        }
        
    except Exception as e:
        import traceback
        return {
            "success": False,
            "response": f"Errore: {str(e)}",
            "time": time.time() - start_time,
            "error": str(e),
            "traceback": traceback.format_exc()
        }


# ============================================
# UI
# ============================================

def get_available_clients() -> list:
    try:
        tags = tools.list_all_tags()
        clients = set()
        for tag in tags.keys():
            for prefix in ['CLIENT_', 'CLIENTE_', 'DATA_', 'DATI_', 'CHAT_']:
                if tag.startswith(prefix):
                    clients.add(tag[len(prefix):].split('_')[0])
                    break
        return sorted(clients)
    except:
        return []


# Sidebar
with st.sidebar:
    st.title("🧠 Agency OS v12.2")
    st.caption("Intelligent Context")
    
    st.divider()
    
    col1, col2 = st.columns(2)
    col1.success("RLM OK")
    try:
        stats = tools.get_database_stats()
        col2.success("DB OK")
        st.metric("Docs", stats.get("total_files", 0))
    except:
        col2.error("DB Err")
    
    st.divider()
    
    st.subheader("Config")
    root_model = st.selectbox("Modello", ["qwen-max", "qwen-plus"], index=0)
    recursive_model = st.selectbox("Sub-LLM", ["qwen-plus", "qwen-turbo"], index=0)
    max_iter = st.slider("Max Iter", 5, 20, 12)
    show_logs = st.checkbox("Log", value=False)
    
    st.divider()
    
    st.subheader("Focus")
    clients = get_available_clients()
    opts = ["(Tutti)"] + clients
    sel = st.selectbox("Cliente", range(len(opts)), format_func=lambda i: opts[i])
    active_client = None if sel == 0 else opts[sel]
    
    st.divider()
    
    st.subheader("Upload")
    files = st.file_uploader("File", type=["pdf","txt","docx","xlsx","csv","md"], accept_multiple_files=True, label_visibility="collapsed")
    tag = st.text_input("Tag", value=f"DATI_{active_client.upper()}" if active_client else "GENERALE")
    dtype = st.selectbox("Tipo", ["Report Dati", "Strategia", "Ricerca"])
    
    if st.button("Upload") and files:
        for f in files:
            try:
                f.seek(0)
                res = requests.post(INGEST_URL, files={"file": (f.name, f)}, data={"client_name": tag, "doc_type": dtype}, timeout=120)
                st.success(f.name) if res.status_code == 200 else st.error(f.name)
            except Exception as e:
                st.error(str(e))
    
    st.divider()
    if st.button("Reset Chat"):
        st.session_state.history = []
        st.rerun()


# Main
st.title("🧠 Agency OS v12.2")
st.caption(f"Focus: {active_client or 'Tutti'} | Storico completo | Comprensione intelligente")

if "history" not in st.session_state:
    st.session_state.history = []

for msg in st.session_state.history:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

prompt = st.chat_input("Chiedi qualcosa...")

if prompt:
    st.session_state.history.append({"role": "user", "content": prompt})
    
    with st.chat_message("user"):
        st.markdown(prompt)
    
    with st.chat_message("assistant"):
        container = st.empty()
        container.info("Elaborazione...")
        
        with st.status("RLM...", expanded=show_logs) as status:
            result = run_rlm(
                query=prompt,
                chat_history=st.session_state.history,
                active_client=active_client,
                model=root_model,
                recursive_model=recursive_model,
                max_iterations=max_iter,
                show_logs=show_logs
            )
            
            status.update(
                label=f"OK in {result['time']:.1f}s" if result["success"] else "Errore",
                state="complete" if result["success"] else "error"
            )
        
        if result["success"]:
            container.markdown(result["response"])
            st.caption(f"⏱️ {result['time']:.1f}s | 🔄 {result.get('iterations', '?')} iter")
            st.session_state.history.append({"role": "assistant", "content": result["response"]})
        else:
            container.error(result.get("error", "Errore"))
            if show_logs and "traceback" in result:
                st.code(result["traceback"])

st.divider()
st.caption("Agency OS v12.2 | RLM + Qwen + Qdrant")
