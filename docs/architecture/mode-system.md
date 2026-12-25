# Mode System

Ulauncher's query handling uses a mode-based architecture. Each mode handles specific types of queries.

## Mode Interface

Located in `ulauncher/modes/mode.py`. Key methods:

- **`matches_query_str(query)`** - Return True if this mode should handle the query
- **`handle_query(query, callback)`** - Process query and call callback with results
- **`activate_result(action_id, result, query, callback)`** - Handle user selecting a result; `action_id` is a key in the `actions` of the result (the first one by default), `callback` receives an effect, which can be a new list of results
- **`get_triggers()`** - Return trigger keywords/shortcuts for this mode
- **`get_fallback_results()`** - Provide results when no specific matches found

## Flow

1. User types → `UlauncherCore` looks for the mode whose trigger has the keyword the query starts with (followed by a space)
2. If there is none, the first mode where `matches_query_str()` returns True is used
3. That mode's `handle_query()` generates results
4. If no mode was found, the triggers of all modes are searched. If nothing matches, `get_fallback_results()` is used
5. User selects result → `activate_result()` performs action

## When to Create a New Mode

Create a mode when adding a new query handler type:

- New syntax to recognize in the query (like math expressions for the calculator)
- New keyword-triggered feature (like file browser)
- New fallback result provider

## Examples

See existing modes in `ulauncher/modes/`:

- `apps/` - Application launcher
- `calc/` - Calculator mode
- `file_browser/` - File navigation
- `extensions/` - Extension query handling
- `shortcuts/` - User defined shortcuts to URLs and scripts
