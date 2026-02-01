# -*- coding: utf-8 -*-
"""
Utility functions for the RLM REPL Client.
VERSIONE 2 - Fix critici:
1. FINAL_VAR cerca variabili alternative se quella richiesta non esiste
2. Migliore gestione del contenuto troncato
3. Logging più dettagliato per debug
"""

import re
from typing import List, Dict, Optional, Tuple, Any


def find_code_blocks(text: str) -> Optional[List[str]]:
    """
    Find REPL code blocks in text wrapped in triple backticks.
    Returns None if no code blocks are found.
    """
    pattern = r'```repl\s*\n(.*?)\n```'
    results = []
    
    for match in re.finditer(pattern, text, re.DOTALL):
        code_content = match.group(1).strip()
        if code_content:
            results.append(code_content)
    
    return results if results else None


def find_final_answer(text: str) -> Optional[Tuple[str, str]]:
    """
    Find FINAL(...) or FINAL_VAR(...) statement in response.
    Returns (type, content) or None.
    
    IMPORTANTE: Cerca in tutto il testo, non solo all'inizio riga.
    """
    # Pattern per FINAL_VAR - più flessibile
    final_var_patterns = [
        r'FINAL_VAR\s*\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)',  # FINAL_VAR(var)
        r'FINAL_VAR\s*\(\s*["\']([a-zA-Z_][a-zA-Z0-9_]*)["\']\s*\)',  # FINAL_VAR("var")
    ]
    
    for pattern in final_var_patterns:
        match = re.search(pattern, text)
        if match:
            var_name = match.group(1).strip()
            return ('FINAL_VAR', var_name)
    
    # Pattern per FINAL() - cattura contenuto multilinea
    # Cerca FINAL( seguito da contenuto fino alla ) di chiusura
    final_pattern = r'FINAL\s*\(\s*(.+?)\s*\)(?:\s*$|\s*\n)'
    match = re.search(final_pattern, text, re.DOTALL)
    if match:
        content = match.group(1).strip()
        # Rimuovi quote se presenti
        if (content.startswith('"') and content.endswith('"')) or \
           (content.startswith("'") and content.endswith("'")):
            content = content[1:-1]
        
        # Se sembra un nome di variabile, trattalo come FINAL_VAR
        if re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', content):
            return ('FINAL_VAR', content)
        
        return ('FINAL', content)
    
    # Pattern alternativo per FINAL con f-string o contenuto complesso
    final_pattern_alt = r'FINAL\s*\(([^)]+)\)'
    match = re.search(final_pattern_alt, text)
    if match:
        content = match.group(1).strip()
        if re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', content):
            return ('FINAL_VAR', content)
        return ('FINAL', content)
    
    return None


def find_best_variable_match(requested_var: str, available_vars: List[str]) -> Optional[str]:
    """
    Trova la migliore variabile alternativa se quella richiesta non esiste.
    
    Priorità:
    1. Variabili che contengono "final", "answer", "result", "report", "analysis"
    2. Variabili che contengono parte del nome richiesto
    3. Variabili con contenuto stringa lungo (probabile risposta)
    """
    # Keywords che indicano una risposta finale
    final_keywords = ['final', 'answer', 'result', 'report', 'analysis', 'summary', 
                      'output', 'response', 'risposta', 'analisi', 'risultato']
    
    # Prima cerca variabili con keywords finali
    for var in available_vars:
        var_lower = var.lower()
        for keyword in final_keywords:
            if keyword in var_lower:
                return var
    
    # Poi cerca variabili che contengono parte del nome richiesto
    requested_lower = requested_var.lower()
    for var in available_vars:
        if requested_lower in var.lower() or var.lower() in requested_lower:
            return var
    
    # Cerca "content" che spesso contiene i dati
    for var in available_vars:
        if 'content' in var.lower() or 'data' in var.lower() or 'dati' in var.lower():
            return var
    
    return None


def check_for_final_answer(response: str, repl_env, logger) -> Optional[str]:
    """
    Check if response contains a final answer.
    
    VERSIONE 2: Se la variabile non esiste, cerca alternative intelligenti.
    """
    result = find_final_answer(response)
    if result is None:
        return None
    
    answer_type, content = result
    
    if answer_type == 'FINAL':
        # Contenuto diretto
        content = content.strip()
        
        # Verifica che non sia un messaggio di stato
        status_phrases = [
            "sto generando", "procedo con", "genero il", "creo il",
            "il report includerà", "l'analisi includerà", 
            "generating", "creating", "processing"
        ]
        content_lower = content.lower()
        for phrase in status_phrases:
            if phrase in content_lower and len(content) < 500:
                logger.log_tool_execution("FINAL_WARNING", 
                    f"Contenuto sembra un messaggio di stato, non una risposta reale: {content[:100]}...")
                # Non restituire - forza a continuare
                return None
        
        logger.log_tool_execution("FINAL", f"Direct content ({len(content)} chars)")
        return content
        
    elif answer_type == 'FINAL_VAR':
        variable_name = content.strip()
        
        # Verifica ambiente REPL
        if repl_env is None:
            logger.log_tool_execution("FINAL_VAR_ERROR", "repl_env is None")
            return "Errore: ambiente REPL non disponibile"
        
        if not hasattr(repl_env, 'locals') or repl_env.locals is None:
            logger.log_tool_execution("FINAL_VAR_ERROR", "repl_env.locals is None")
            return "Errore: variabili REPL non disponibili"
        
        # Lista variabili disponibili (escludi funzioni e built-in)
        available_vars = []
        for k, v in repl_env.locals.items():
            if not k.startswith('_') and not callable(v):
                available_vars.append(k)
        
        logger.log_tool_execution("FINAL_VAR_DEBUG", 
            f"Cercando '{variable_name}'. Disponibili: {available_vars}")
        
        # Caso 1: La variabile esiste
        if variable_name in repl_env.locals:
            value = repl_env.locals[variable_name]
            
            # Verifica che non sia una funzione
            if callable(value):
                logger.log_tool_execution("FINAL_VAR_ERROR", 
                    f"'{variable_name}' è una funzione, non una variabile con contenuto")
                # Cerca alternativa
                alt_var = find_best_variable_match(variable_name, available_vars)
                if alt_var:
                    value = repl_env.locals[alt_var]
                    logger.log_tool_execution("FINAL_VAR_FALLBACK", 
                        f"Usando '{alt_var}' invece di '{variable_name}'")
                else:
                    return f"Errore: '{variable_name}' è una funzione. Variabili disponibili: {available_vars}"
            
            final_value = str(value) if not isinstance(value, str) else value
            
            # Verifica contenuto minimo
            if len(final_value) < 50:
                logger.log_tool_execution("FINAL_VAR_WARNING", 
                    f"Contenuto molto breve ({len(final_value)} chars): {final_value}")
            
            logger.log_tool_execution("FINAL_VAR_SUCCESS", 
                f"Retrieved '{variable_name}' ({len(final_value)} chars)")
            return final_value
        
        # Caso 2: La variabile NON esiste - cerca alternative
        else:
            logger.log_tool_execution("FINAL_VAR_MISSING", 
                f"Variabile '{variable_name}' non trovata")
            
            # Cerca la migliore alternativa
            alt_var = find_best_variable_match(variable_name, available_vars)
            
            if alt_var:
                value = repl_env.locals[alt_var]
                if not callable(value):
                    final_value = str(value) if not isinstance(value, str) else value
                    
                    # Verifica che sia un contenuto sostanzioso
                    if len(final_value) > 100:
                        logger.log_tool_execution("FINAL_VAR_FALLBACK", 
                            f"Usando '{alt_var}' ({len(final_value)} chars) invece di '{variable_name}'")
                        return final_value
            
            # Ultima risorsa: cerca qualsiasi variabile stringa lunga
            for var in available_vars:
                value = repl_env.locals[var]
                if isinstance(value, str) and len(value) > 500:
                    logger.log_tool_execution("FINAL_VAR_RESCUE", 
                        f"Trovata variabile stringa '{var}' ({len(value)} chars)")
                    return value
            
            # Nessuna alternativa trovata
            return f"Variabile '{variable_name}' non trovata. Variabili disponibili: {available_vars}"
    
    return None


def add_execution_result_to_messages(
    messages: List[Dict[str, str]], 
    code: str, 
    result: str,
    max_character_length: int = 50000,
) -> List[Dict[str, str]]:
    """
    Add code execution result to the conversation messages.
    """
    # Truncate result if needed
    if len(result) > max_character_length:
        half = max_character_length // 2 - 100
        result = result[:half] + "\n\n... [TRONCATO - " + str(len(result) - max_character_length) + " chars omessi] ...\n\n" + result[-half:]
    
    # Truncate code if too long
    if len(code) > 5000:
        code = code[:5000] + "\n... [CODICE TRONCATO]"
    
    execution_message = {
        "role": "user",
        "content": f"Codice eseguito:\n```python\n{code}\n```\n\nOutput REPL:\n{result}"
    }
    messages.append(execution_message)
    return messages


def format_execution_result(
    stdout: str,
    stderr: str,
    locals_dict: Dict[str, Any],
    truncate_length: int = 200
) -> str:
    """
    Format the execution result as a string for display.
    """
    result_parts = []
    
    if stdout:
        # Limita stdout per evitare overflow
        if len(stdout) > 15000:
            stdout = stdout[:7000] + "\n\n... [OUTPUT TRONCATO] ...\n\n" + stdout[-3000:]
        result_parts.append(stdout)
    
    if stderr:
        result_parts.append(f"STDERR: {stderr}")
    
    # Mostra variabili chiave (escludi funzioni e interni)
    important_vars = []
    for key, value in locals_dict.items():
        if not key.startswith('_') and not callable(value):
            try:
                if isinstance(value, str):
                    preview = f"'{value[:truncate_length]}...'" if len(value) > truncate_length else f"'{value}'"
                    important_vars.append(f"{key}={preview}")
                elif isinstance(value, (int, float, bool)):
                    important_vars.append(f"{key}={value}")
                elif isinstance(value, (list, dict)):
                    preview = str(value)[:truncate_length]
                    important_vars.append(f"{key}={preview}...")
            except:
                important_vars.append(f"{key}=<{type(value).__name__}>")
    
    if important_vars:
        result_parts.append(f"\nVariabili REPL: {important_vars}")
    
    return "\n".join(result_parts) if result_parts else "Nessun output"


def execute_code(repl_env, code: str, repl_env_logger, logger) -> str:
    """
    Execute code in the REPL environment and return formatted result.
    """
    try:
        result = repl_env.code_execution(code)
        
        formatted_result = format_execution_result(
            result.stdout, result.stderr, result.locals
        )
        
        repl_env_logger.log_execution(code, result.stdout, result.stderr, result.execution_time)
        repl_env_logger.display_last()
        
        logger.log_tool_execution("CODE_EXECUTION", 
            formatted_result[:500] + "..." if len(formatted_result) > 500 else formatted_result)
        
        return formatted_result
        
    except Exception as e:
        error_msg = f"Errore esecuzione codice: {str(e)}"
        logger.log_tool_execution("CODE_ERROR", error_msg)
        return error_msg


def process_code_execution(
    response: str,
    messages: List[Dict[str, str]],
    repl_env,
    repl_env_logger,
    logger,
) -> List[Dict[str, str]]:
    """
    Process code execution from the model response.
    """
    code_blocks = find_code_blocks(response)
    
    if code_blocks:
        for code in code_blocks:
            execution_result = execute_code(repl_env, code, repl_env_logger, logger)
            messages = add_execution_result_to_messages(messages, code, execution_result)
    
    return messages


def convert_context_for_repl(context):
    """
    Convert REPL context to appropriate format.
    """
    if isinstance(context, dict):
        return context, None
    elif isinstance(context, str):
        return None, context
    elif isinstance(context, list):
        if len(context) > 0 and isinstance(context[0], dict):
            if "content" in context[0]:
                return [msg.get("content", "") for msg in context], None
            return context, None
        return context, None
    return context, None


def estimate_token_count(text: str) -> int:
    """Stima approssimativa del numero di token."""
    return len(text) // 4


def truncate_messages_if_needed(
    messages: List[Dict[str, str]], 
    max_tokens: int = 25000
) -> List[Dict[str, str]]:
    """
    Trunca la history se supera il limite di token.
    Mantiene sempre il primo messaggio (system) e gli ultimi N messaggi.
    """
    if not messages:
        return messages
    
    total_text = "".join(m.get("content", "") for m in messages)
    estimated_tokens = estimate_token_count(total_text)
    
    if estimated_tokens <= max_tokens:
        return messages
    
    # Mantieni system prompt e ultimi 6 messaggi
    if len(messages) <= 7:
        return messages
    
    system_msg = messages[0] if messages[0].get("role") == "system" else None
    recent_msgs = messages[-6:]
    
    truncation_notice = {
        "role": "user", 
        "content": "[... conversazione precedente omessa per limiti di contesto ...]"
    }
    
    if system_msg:
        return [system_msg, truncation_notice] + recent_msgs
    return [truncation_notice] + recent_msgs
