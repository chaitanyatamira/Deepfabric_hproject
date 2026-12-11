"""AI features (RULES 11): exception summaries and note -> proposed actions.

The model never writes domain data. It reads facts, returns structured JSON, and the server
checks it, previews it, and applies it only when the planner confirms.
"""
