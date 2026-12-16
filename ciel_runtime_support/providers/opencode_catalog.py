"""Official OpenCode Console and Go chat metadata captured on 2026-12-15.

Sources: public, unauthenticated https://opencode.ai/inference/v1/models and
https://opencode.ai/inference/go/v1/models. Console has 129 rows (85 chat), Go
has 38 rows (32 chat). Only exact ``type == "chat"`` entries are choices.
Names, limits, modalities, raw capabilities and ``recommended_api`` are preserved
verbatim, along with per-API capabilities and compatibility. Execution metadata
(``base_url``, ``sdk``, ``path``) is excluded; model-name-derived limits are never
used. Full projected source rows, including excluded types, live in the dated
test fixture.

Live discovery is authoritative for availability. Legacy 2026-11-15 protocol
maps preserve routing for stored/custom models absent from today's catalogs and
freeze the input to the historical 2026-11-15 configuration migration. Routes
for chat models dropped after that freeze live in the separate retired maps.
"""

# Union Alpha's historical published limits (https://models.dev/api.json).
OPENCODE_UNION_ALPHA_CONTEXT_WINDOW = 262144
OPENCODE_UNION_ALPHA_MAX_OUTPUT_TOKENS = 131072

OPENCODE_API_PROTOCOLS = {
    "chat-completions": "openai_chat",
    "messages": "anthropic_messages",
    "responses": "openai_responses",
    "generate-content": "google_generative",
    "interactions": "google_generative",
}

OPENCODE_CONSOLE_MODEL_METADATA = {
    "big-pickle": {
        "name": "Big Pickle",
        "type": "chat",
        "limit": {"context": 200000, "input": 160000, "output": 32000},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True},
            "structured_output": True,
            "temperature": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {"tools": {"updates": [], "async": False}},
            }
        },
        "recommended_api": "chat-completions",
    },
    "mimo-v2.6-flash-free": {
        "name": "MiMo-V2.6-Flash Free",
        "type": "chat",
        "limit": {"context": 200000, "output": 32000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "image/bmp",
                "audio/mpeg",
                "audio/wav",
                "audio/flac",
                "audio/mp4",
                "audio/ogg",
                "video/mp4",
                "video/quicktime",
                "video/x-msvideo",
                "video/x-ms-wmv",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True},
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "deepseek-v4.1-flash-free": {
        "name": "DeepSeek V4.1 Flash 1214 Free",
        "type": "chat",
        "limit": {"context": 200000, "output": 32000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "high", "max"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "claude-fable-5": {
        "name": "Claude Fable 5",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 512,
                }
            },
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "claude-fable-5-1": {
        "name": "Claude Fable 5.1",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 512,
                }
            },
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none"],
                        "search": True,
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "claude-haiku-4-5": {
        "name": "Claude Haiku 4.5",
        "type": "chat",
        "limit": {"context": 200000, "output": 64000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "budget": {"min": 1024}},
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 4096,
                }
            },
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "claude-haiku-5-5": {
        "name": "Claude Haiku 5.5",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 512,
                }
            },
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "claude-opus-4-5": {
        "name": "Claude Opus 4.5",
        "type": "chat",
        "limit": {"context": 200000, "output": 64000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high"],
                "budget": {"min": 1024},
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 4096,
                }
            },
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "claude-opus-4-6": {
        "name": "Claude Opus 4.6",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "max"],
                "budget": {"min": 1024},
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 4096,
                }
            },
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "claude-opus-4-7": {
        "name": "Claude Opus 4.7",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 2048,
                }
            },
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "claude-opus-4-8": {
        "name": "Claude Opus 4.8",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 1024,
                }
            },
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
            "service_tier": ["fast"],
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "claude-opus-5": {
        "name": "Claude Opus 5",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 512,
                }
            },
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["fast"],
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "claude-opus-5-5": {
        "name": "Claude Opus 5.5",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 512,
                }
            },
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["fast"],
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none"],
                        "search": True,
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "claude-sonnet-4-6": {
        "name": "Claude Sonnet 4.6",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "max"],
                "budget": {"min": 1024},
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 1024,
                }
            },
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "claude-sonnet-5": {
        "name": "Claude Sonnet 5",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 1024,
                }
            },
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "updates": [],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "claude-sonnet-5-5": {
        "name": "Claude Sonnet 5.5",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 512,
                }
            },
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none"],
                        "search": True,
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "deepseek-v4.1-flash": {
        "name": "DeepSeek V4.1 Flash 1214",
        "type": "chat",
        "limit": {"context": 1000000, "output": 384000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "high", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "deepseek-v4-pro": {
        "name": "DeepSeek V4 Pro",
        "type": "chat",
        "limit": {"context": 1000000, "output": 384000},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "toggle": True, "effort": ["high", "max"]},
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "gemini-3.5-flash": {
        "name": "Gemini 3.5 Flash",
        "type": "chat",
        "limit": {"context": 1048576, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/png",
                "image/jpeg",
                "image/webp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
                "audio/wav",
                "audio/mp3",
                "audio/aiff",
                "audio/aac",
                "audio/ogg",
                "audio/flac",
                "audio/mpeg",
                "audio/m4a",
                "audio/l16",
                "audio/opus",
                "audio/alaw",
                "audio/mulaw",
                "audio/webm",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["minimal", "low", "medium", "high"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "generate-content": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
            "interactions": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
        },
        "recommended_api": "interactions",
    },
    "gemini-3.5-flash-lite": {
        "name": "Gemini 3.5 Flash Lite",
        "type": "chat",
        "limit": {"context": 1048576, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/png",
                "image/jpeg",
                "image/webp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
                "audio/wav",
                "audio/mp3",
                "audio/aiff",
                "audio/aac",
                "audio/ogg",
                "audio/flac",
                "audio/mpeg",
                "audio/m4a",
                "audio/l16",
                "audio/opus",
                "audio/alaw",
                "audio/mulaw",
                "audio/webm",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["minimal", "low", "medium", "high"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "generate-content": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
            "interactions": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
        },
        "recommended_api": "interactions",
    },
    "gemini-3.6-flash": {
        "name": "Gemini 3.6 Flash",
        "type": "chat",
        "limit": {"context": 1048576, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/png",
                "image/jpeg",
                "image/webp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
                "audio/wav",
                "audio/mp3",
                "audio/aiff",
                "audio/aac",
                "audio/ogg",
                "audio/flac",
                "audio/mpeg",
                "audio/m4a",
                "audio/l16",
                "audio/opus",
                "audio/alaw",
                "audio/mulaw",
                "audio/webm",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["minimal", "low", "medium", "high"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "generate-content": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
            "interactions": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
        },
        "recommended_api": "interactions",
    },
    "gemini-3.7-flash": {
        "name": "Gemini 3.7 Flash",
        "type": "chat",
        "limit": {"context": 1048576, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/png",
                "image/jpeg",
                "image/webp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
                "audio/wav",
                "audio/mp3",
                "audio/aiff",
                "audio/aac",
                "audio/ogg",
                "audio/flac",
                "audio/mpeg",
                "audio/m4a",
                "audio/l16",
                "audio/opus",
                "audio/alaw",
                "audio/mulaw",
                "audio/webm",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "medium", "high"]},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "generate-content": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
            "interactions": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
        },
        "recommended_api": "interactions",
    },
    "gemini-3.8-flash": {
        "name": "Gemini 3.8 Flash",
        "type": "chat",
        "limit": {"context": 1048576, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/png",
                "image/jpeg",
                "image/webp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
                "audio/wav",
                "audio/mp3",
                "audio/aiff",
                "audio/aac",
                "audio/ogg",
                "audio/flac",
                "audio/mpeg",
                "audio/m4a",
                "audio/l16",
                "audio/opus",
                "audio/alaw",
                "audio/mulaw",
                "audio/webm",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "medium", "high"]},
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "generate-content": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
            "interactions": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
        },
        "recommended_api": "interactions",
    },
    "gemini-4-argon": {
        "name": "Gemini 4 Argon",
        "type": "chat",
        "limit": {"context": 1048576, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/png",
                "image/jpeg",
                "image/webp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
                "audio/wav",
                "audio/mp3",
                "audio/aiff",
                "audio/aac",
                "audio/ogg",
                "audio/flac",
                "audio/mpeg",
                "audio/m4a",
                "audio/l16",
                "audio/opus",
                "audio/alaw",
                "audio/mulaw",
                "audio/webm",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "medium", "high"]},
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "generate-content": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
            "interactions": {
                "capabilities": {
                    "system_updates": True,
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": ["add", "remove", "replace"],
                        "async": False,
                    },
                }
            },
        },
        "recommended_api": "interactions",
    },
    "glm-5.3": {
        "name": "GLM-5.3",
        "type": "chat",
        "limit": {"context": 1000000, "output": 131072},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "high", "max"]},
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {"choice": ["auto"], "updates": [], "async": False}
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "glm-5.3-flash": {
        "name": "GLM-5.3-Flash",
        "type": "chat",
        "limit": {"context": 1000000, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "video/mp4",
                "video/x-matroska",
                "video/quicktime",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "high", "max"]},
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {"choice": ["auto"], "updates": [], "async": False}
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "gpt-5": {
        "name": "GPT-5",
        "type": "chat",
        "limit": {"context": 400000, "input": 272000, "output": 128000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["minimal", "low", "medium", "high"],
            },
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
            "service_tier": ["priority", "flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5-codex": {
        "name": "GPT-5 Codex",
        "type": "chat",
        "limit": {"context": 400000, "input": 272000, "output": 128000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "medium", "high"]},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.1": {
        "name": "GPT-5.1",
        "type": "chat",
        "limit": {"context": 400000, "input": 272000, "output": 128000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
            "service_tier": ["priority", "flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.1-codex": {
        "name": "GPT-5.1 Codex",
        "type": "chat",
        "limit": {"context": 400000, "input": 272000, "output": 128000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "medium", "high"]},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.1-codex-max": {
        "name": "GPT-5.1 Codex Max",
        "type": "chat",
        "limit": {"context": 400000, "input": 272000, "output": 128000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.1-codex-mini": {
        "name": "GPT-5.1 Codex Mini",
        "type": "chat",
        "limit": {"context": 400000, "input": 272000, "output": 128000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "medium", "high"]},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.2": {
        "name": "GPT-5.2",
        "type": "chat",
        "limit": {"context": 400000, "input": 272000, "output": 128000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
            "service_tier": ["priority", "flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.2-codex": {
        "name": "GPT-5.2 Codex",
        "type": "chat",
        "limit": {"context": 400000, "input": 272000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.3-codex": {
        "name": "GPT-5.3 Codex",
        "type": "chat",
        "limit": {"context": 400000, "input": 272000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.3-codex-spark": {
        "name": "GPT-5.3 Codex Spark",
        "type": "chat",
        "limit": {"context": 128000, "input": 128000, "output": 128000},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "responses": {"capabilities": {"tools": {"updates": [], "async": False}}}
        },
        "recommended_api": "responses",
    },
    "gpt-5.4": {
        "name": "GPT-5.4",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
            "service_tier": ["priority", "flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.4-mini": {
        "name": "GPT-5.4 Mini",
        "type": "chat",
        "limit": {"context": 400000, "input": 272000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
            "service_tier": ["priority", "flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.4-nano": {
        "name": "GPT-5.4 Nano",
        "type": "chat",
        "limit": {"context": 400000, "input": 272000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
            "service_tier": ["flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.4-pro": {
        "name": "GPT-5.4 Pro",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["medium", "high", "xhigh"]},
            "structured_output": False,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
            "service_tier": ["flex"],
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.5": {
        "name": "GPT-5.5",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
            "service_tier": ["priority", "flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.5-pro": {
        "name": "GPT-5.5 Pro",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["medium", "high", "xhigh"]},
            "structured_output": False,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
            "service_tier": ["flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.6-luna": {
        "name": "GPT-5.6 Luna",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["priority", "flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": ["add", "remove", "replace"],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.6-sol": {
        "name": "GPT-5.6 Sol",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["priority", "flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": ["add", "remove", "replace"],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-6-astra": {
        "name": "GPT-6 Astra",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["priority", "flex", "ultrafast"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-6-sol": {
        "name": "GPT-6 Sol",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["priority", "flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-6.1-sol": {
        "name": "GPT-6.1 Sol",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["priority", "flex", "ultrafast"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-6-luna": {
        "name": "GPT-6 Luna",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["priority", "flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-5.6-terra": {
        "name": "GPT-5.6 Terra",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["priority", "flex"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": ["add", "remove", "replace"],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "grok-4.5": {
        "name": "Grok 4.5",
        "type": "chat",
        "limit": {"context": 500000, "output": 500000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "medium", "high"]},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "grok-4.6": {
        "name": "Grok 4.6",
        "type": "chat",
        "limit": {"context": 500000, "output": 500000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "grok-4.7": {
        "name": "Grok 4.7",
        "type": "chat",
        "limit": {"context": 500000, "output": 500000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "grok-build-0.1": {
        "name": "Grok Build 0.1",
        "type": "chat",
        "limit": {"context": 256000, "output": 256000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "application/pdf"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "kimi-k3": {
        "name": "Kimi K3",
        "type": "chat",
        "limit": {"context": 1048576, "output": 1048576},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "image/bmp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "high", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required"],
                        "updates": ["add"],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "minimax-m2.5": {
        "name": "MiniMax-M2.5",
        "type": "chat",
        "limit": {"context": 204800, "output": 131072},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True},
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {"tools": {"updates": [], "async": False}},
            }
        },
        "recommended_api": "chat-completions",
    },
    "minimax-m2.7": {
        "name": "MiniMax-M2.7",
        "type": "chat",
        "limit": {"context": 204800, "output": 131072},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True},
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {"tools": {"updates": [], "async": False}},
            }
        },
        "recommended_api": "chat-completions",
    },
    "minimax-m3": {
        "name": "MiniMax-M3",
        "type": "chat",
        "limit": {"context": 512000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "video/x-msvideo",
                "video/quicktime",
                "video/x-matroska",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "toggle": True},
            "cache": {"implicit": True},
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {"choice": ["auto"], "updates": [], "async": False}
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "muse-spark-1.2": {
        "name": "Muse Spark 1.2",
        "type": "chat",
        "limit": {"context": 1048576, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "application/pdf",
                "audio/mpeg",
                "audio/wav",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["minimal", "low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "responses": {"capabilities": {"tools": {"updates": [], "async": False}}}
        },
        "recommended_api": "responses",
    },
    "muse-spark-1.3": {
        "name": "Muse Spark 1.3",
        "type": "chat",
        "limit": {"context": 1048576, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "application/pdf",
                "audio/mpeg",
                "audio/wav",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["minimal", "low", "medium", "high", "xhigh"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "responses": {"capabilities": {"tools": {"updates": [], "async": False}}}
        },
        "recommended_api": "responses",
    },
    "muse-wonder-1.0": {
        "name": "Muse Wonder",
        "type": "chat",
        "limit": {"context": 1048576, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "application/pdf",
                "audio/mpeg",
                "audio/wav",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["minimal", "low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "responses": {"capabilities": {"tools": {"updates": [], "async": False}}}
        },
        "recommended_api": "responses",
    },
    "mistral-large-4": {
        "name": "Mistral Large 4",
        "type": "chat",
        "limit": {"context": 524288, "output": 262144},
        "modalities": {
            "input": ["text", "image/png", "image/jpeg", "image/webp", "image/gif"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["none", "high"]},
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "chat-completions",
    },
    "qwen3.5-plus": {
        "name": "Qwen3.5 Plus",
        "type": "chat",
        "limit": {"context": 262144, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/bmp",
                "image/jpeg",
                "image/png",
                "image/tiff",
                "image/webp",
                "image/heic",
                "video/mp4",
                "video/x-msvideo",
                "video/x-matroska",
                "video/quicktime",
                "video/x-flv",
                "video/x-ms-wmv",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "toggle": True, "budget": {}},
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "qwen3.6-plus": {
        "name": "Qwen3.6 Plus",
        "type": "chat",
        "limit": {"context": 262144, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/bmp",
                "image/jpeg",
                "image/png",
                "image/tiff",
                "image/webp",
                "image/heic",
                "video/mp4",
                "video/x-msvideo",
                "video/x-matroska",
                "video/quicktime",
                "video/x-flv",
                "video/x-ms-wmv",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "toggle": True, "budget": {}},
            "cache": {"explicit": {"ttl": ["5m"]}},
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "qwen3.8-flash": {
        "name": "Qwen3.8 Flash",
        "type": "chat",
        "limit": {"context": 1000000, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/bmp",
                "image/jpeg",
                "image/png",
                "image/tiff",
                "image/webp",
                "image/heic",
                "video/mp4",
                "video/x-msvideo",
                "video/x-matroska",
                "video/quicktime",
                "video/x-flv",
                "video/x-ms-wmv",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "medium", "xhigh"],
                "budget": {},
            },
            "cache": {"implicit": True, "explicit": {"ttl": ["5m"]}},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "qwen3.8-max": {
        "name": "Qwen3.8 Max",
        "type": "chat",
        "limit": {"context": 262144, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/bmp",
                "image/jpeg",
                "image/png",
                "image/tiff",
                "image/webp",
                "image/heic",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "medium", "xhigh"],
                "budget": {"min": 1024},
            },
            "cache": {"implicit": True},
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "tool"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "iceman-free": {
        "name": "Iceman Free",
        "type": "chat",
        "limit": {"context": 262144, "output": 131072},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True},
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "capabilities": {"tools": {"updates": [], "async": False}}
            }
        },
        "recommended_api": "chat-completions",
    },
    "nemotron-3.5-super-vl-free": {
        "name": "Nemotron 3.5 Super VL Free",
        "type": "chat",
        "limit": {"context": 1048576, "input": 1048576, "output": 131072},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "minimal", "low", "medium", "high", "xhigh"],
            },
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {"tools": {"updates": [], "async": False}},
            }
        },
        "recommended_api": "chat-completions",
    },
    "nemotron-3.5-lightning-free": {
        "name": "Nemotron 3.5 Lightning Free",
        "type": "chat",
        "limit": {"context": 262144, "output": 262144},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {"tools": {"updates": [], "async": False}},
            }
        },
        "recommended_api": "chat-completions",
    },
    "muse-ember-1.0": {
        "name": "Muse Ember 1.0",
        "type": "chat",
        "limit": {"context": 1048576, "output": 270000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["minimal", "low", "medium", "high", "xhigh", "max"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "responses": {"capabilities": {"tools": {"updates": [], "async": False}}}
        },
        "recommended_api": "responses",
    },
    "claude-fable-5-2": {
        "name": "Claude Fable 5.2",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {
                "explicit": {
                    "ttl": ["5m", "1h"],
                    "max_breakpoints": 4,
                    "targets": ["tools", "system", "messages"],
                    "min_tokens": 512,
                }
            },
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["fast"],
            "batch": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none"],
                        "search": True,
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "gemini-4-carbon": {
        "name": "Gemini 4 Carbon",
        "type": "chat",
        "limit": {"context": 1048576, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/png",
                "image/jpeg",
                "image/webp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
                "audio/wav",
                "audio/mp3",
                "audio/aiff",
                "audio/aac",
                "audio/ogg",
                "audio/flac",
                "audio/mpeg",
                "audio/m4a",
                "audio/l16",
                "audio/opus",
                "audio/alaw",
                "audio/mulaw",
                "audio/webm",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "medium", "high"]},
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "generate-content": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
            "interactions": {
                "capabilities": {
                    "system_updates": True,
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": ["add", "remove", "replace"],
                        "async": False,
                    },
                }
            },
        },
        "recommended_api": "interactions",
    },
    "gemini-4-hydrogen": {
        "name": "Gemini 4 Hydrogen",
        "type": "chat",
        "limit": {"context": 1048576, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/png",
                "image/jpeg",
                "image/webp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
                "audio/wav",
                "audio/mp3",
                "audio/aiff",
                "audio/aac",
                "audio/ogg",
                "audio/flac",
                "audio/mpeg",
                "audio/m4a",
                "audio/l16",
                "audio/opus",
                "audio/alaw",
                "audio/mulaw",
                "audio/webm",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "default": {"type": "effort", "value": "high"},
                "effort": ["low", "medium", "high", "xhigh"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "generate-content": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
            "interactions": {
                "capabilities": {
                    "system_updates": True,
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": ["add", "remove", "replace"],
                        "async": False,
                    },
                }
            },
        },
        "recommended_api": "interactions",
    },
    "hy4-flash-free": {
        "name": "Hy4 flash Free",
        "type": "chat",
        "limit": {"context": 1048576, "input": 983040, "output": 65536},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/webp", "image/gif"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["none", "high"]},
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "capabilities": {"tools": {"updates": [], "async": False}}
            }
        },
        "recommended_api": "chat-completions",
    },
    "gpt-6.2-sol": {
        "name": "GPT-6.2 Sol",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["priority", "ultrafast"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-6.2-astra": {
        "name": "GPT-6.2 Astra",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["priority", "ultrafast"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gemini-4-neon": {
        "name": "Gemini 4 Neon",
        "type": "chat",
        "limit": {"context": 1048576, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/png",
                "image/jpeg",
                "image/webp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
                "audio/wav",
                "audio/mp3",
                "audio/aiff",
                "audio/aac",
                "audio/ogg",
                "audio/flac",
                "audio/mpeg",
                "audio/m4a",
                "audio/l16",
                "audio/opus",
                "audio/alaw",
                "audio/mulaw",
                "audio/webm",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "default": {"type": "effort", "value": "high"},
                "effort": ["low", "medium", "high", "xhigh"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
            "batch": True,
        },
        "api": {
            "generate-content": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
            "interactions": {
                "capabilities": {
                    "system_updates": True,
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": ["add", "remove", "replace"],
                        "async": False,
                    },
                }
            },
        },
        "recommended_api": "interactions",
    },
    "kimi-k3.1-pro": {
        "name": "Kimi K3.1 Pro",
        "type": "chat",
        "limit": {"context": 1048576, "output": 1048576},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "image/bmp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "default": {"type": "effort", "value": "max"},
                "effort": ["low", "high", "max"],
            },
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "subq-savant-1.4-free": {
        "name": "SubQ Savant 1.4 Free",
        "type": "chat",
        "limit": {"context": 4194304, "output": 4194304},
        "modalities": {
            "input": [
                "text",
                "image/png",
                "image/jpeg",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "default": {"type": "effort", "value": "high"},
                "effort": ["low", "high", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": True,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {"choice": ["auto", "none"], "updates": [], "async": False}
                }
            }
        },
        "recommended_api": "responses",
    },
    "deepseek-v4.1-flash-ultra-fast": {
        "name": "DeepSeek V4.1 Flash 1214 Ultra Fast",
        "type": "chat",
        "limit": {"context": 1000000, "output": 384000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "high", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "amazon-ergo-1.0": {
        "name": "Amazon Ergo 1.0",
        "type": "chat",
        "limit": {"context": 1048576, "output": 131072},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "default": {"type": "effort", "value": "medium"},
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": True},
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "capabilities": {"tools": {"updates": [], "async": False}}
            }
        },
        "recommended_api": "chat-completions",
    },
    "qwen3.8-omni-flash": {
        "name": "Qwen3.8 Omni Flash",
        "type": "chat",
        "limit": {"context": 1000000, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/bmp",
                "image/jpeg",
                "image/png",
                "image/tiff",
                "image/webp",
                "image/heic",
                "audio/amr",
                "audio/wav",
                "audio/3gpp",
                "audio/aac",
                "audio/mpeg",
                "video/mp4",
                "video/x-msvideo",
                "video/x-matroska",
                "video/quicktime",
                "video/x-flv",
                "video/x-ms-wmv",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "default": {"type": "effort", "value": "xhigh"},
                "effort": ["none", "low", "medium", "xhigh"],
                "budget": {},
            },
            "cache": {"implicit": {"min_tokens": 1024}},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
            "stream_usage": True,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "tool"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "muse-ember-1.1-free": {
        "name": "Muse Ember 1.1 Free",
        "type": "chat",
        "limit": {"context": 1048576, "output": 270000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["minimal", "low", "medium", "high", "xhigh", "max"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "responses": {"capabilities": {"tools": {"updates": [], "async": False}}}
        },
        "recommended_api": "responses",
    },
    "flint-v1.1-free": {
        "name": "Flint 1.1 Free",
        "type": "chat",
        "limit": {"context": 262144, "output": 262144},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True},
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "gpt-6.3-astra": {
        "name": "GPT-6.3 Astra",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
                "audio/wav",
                "audio/mpeg",
                "audio/mp4",
                "audio/webm",
                "audio/ogg",
                "audio/pcm",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
            "service_tier": ["priority"],
            "batch": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "deepseek-v4.1-flash-fast": {
        "name": "DeepSeek V4.1 Flash 1214 Fast",
        "type": "chat",
        "limit": {"context": 1000000, "output": 384000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "high", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
}

OPENCODE_GO_MODEL_METADATA = {
    "deepseek-v4.1-flash": {
        "name": "DeepSeek V4.1 Flash 1214",
        "type": "chat",
        "limit": {"context": 1000000, "output": 384000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "high", "max"]},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "deepseek-v4-pro": {
        "name": "DeepSeek V4 Pro",
        "type": "chat",
        "limit": {"context": 1000000, "output": 384000},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["high", "max"]},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "glm-5.3": {
        "name": "GLM-5.3",
        "type": "chat",
        "limit": {"context": 1000000, "output": 131072},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "high", "max"]},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {"choice": ["auto"], "updates": [], "async": False}
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "grok-4.7": {
        "name": "Grok 4.7",
        "type": "chat",
        "limit": {"context": 500000, "output": 500000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "muse-spark-1.2-contributor": {
        "name": "Muse Spark 1.2 Contributor",
        "type": "chat",
        "limit": {"context": 1048576, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "application/pdf",
                "audio/mpeg",
                "audio/wav",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["minimal", "low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "responses": {"capabilities": {"tools": {"updates": [], "async": False}}}
        },
        "recommended_api": "responses",
    },
    "muse-spark-1.3-contributor": {
        "name": "Muse Spark 1.3 Contributor",
        "type": "chat",
        "limit": {"context": 1048576, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "application/pdf",
                "audio/mpeg",
                "audio/wav",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["minimal", "low", "medium", "high", "xhigh"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "responses": {"capabilities": {"tools": {"updates": [], "async": False}}}
        },
        "recommended_api": "responses",
    },
    "glm-5.3-flash": {
        "name": "GLM-5.3-Flash",
        "type": "chat",
        "limit": {"context": 1000000, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "video/mp4",
                "video/x-matroska",
                "video/quicktime",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "high", "max"]},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {"choice": ["auto"], "updates": [], "async": False}
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "gpt-5.6-luna": {
        "name": "GPT-5.6 Luna",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh", "max"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": ["add", "remove", "replace"],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "gpt-6-luna": {
        "name": "GPT-6 Luna",
        "type": "chat",
        "limit": {"context": 1050000, "input": 922000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["none", "low", "medium", "high", "xhigh", "max"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "freeform": ["text", "lark", "regex"],
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "responses",
    },
    "claude-haiku-5-5": {
        "name": "Claude Haiku 5.5",
        "type": "chat",
        "limit": {"context": 1000000, "output": 128000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": True,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "search": True,
                        "updates": ["add", "remove", "replace"],
                        "async": True,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "kimi-k3": {
        "name": "Kimi K3",
        "type": "chat",
        "limit": {"context": 1048576, "output": 1048576},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "image/bmp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["max"]},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required"],
                        "updates": ["add"],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "mimo-v2.6-flash": {
        "name": "MiMo-V2.6-Flash",
        "type": "chat",
        "limit": {"context": 1048576, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "image/bmp",
                "audio/mpeg",
                "audio/wav",
                "audio/flac",
                "audio/mp4",
                "audio/ogg",
                "video/mp4",
                "video/quicktime",
                "video/x-msvideo",
                "video/x-ms-wmv",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True},
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "mimo-v2.6-pro": {
        "name": "MiMo-V2.6-Pro",
        "type": "chat",
        "limit": {"context": 1048576, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "image/bmp",
                "audio/mpeg",
                "audio/wav",
                "audio/flac",
                "audio/mp4",
                "audio/ogg",
                "video/mp4",
                "video/quicktime",
                "video/x-msvideo",
                "video/x-ms-wmv",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True},
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "minimax-m3": {
        "name": "MiniMax-M3",
        "type": "chat",
        "limit": {"context": 1000000, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "video/x-msvideo",
                "video/quicktime",
                "video/x-matroska",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "toggle": True},
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {"choice": ["auto"], "updates": [], "async": False}
                }
            }
        },
        "recommended_api": "messages",
    },
    "minimax-m3.1-flash": {
        "name": "MiniMax M3.1 Flash",
        "type": "chat",
        "limit": {"context": 1000000, "output": 524288},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "video/x-msvideo",
                "video/quicktime",
                "video/x-matroska",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {"choice": ["auto"], "updates": [], "async": False}
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "qwen3.8-max": {
        "name": "Qwen3.8 Max",
        "type": "chat",
        "limit": {"context": 1000000, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/bmp",
                "image/jpeg",
                "image/png",
                "image/tiff",
                "image/webp",
                "image/heic",
                "video/mp4",
                "video/x-msvideo",
                "video/x-matroska",
                "video/quicktime",
                "video/x-flv",
                "video/x-ms-wmv",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "medium", "xhigh"],
                "budget": {"max": 262144},
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "qwen3.8-flash": {
        "name": "Qwen3.8 Flash",
        "type": "chat",
        "limit": {"context": 1000000, "output": 131072},
        "modalities": {
            "input": [
                "text",
                "image/bmp",
                "image/jpeg",
                "image/png",
                "image/tiff",
                "image/webp",
                "image/heic",
                "video/mp4",
                "video/x-msvideo",
                "video/x-matroska",
                "video/quicktime",
                "video/x-flv",
                "video/x-ms-wmv",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "medium", "xhigh"],
                "budget": {},
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "qwen3.7-plus": {
        "name": "Qwen3.7 Plus",
        "type": "chat",
        "limit": {"context": 1000000, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/bmp",
                "image/jpeg",
                "image/png",
                "image/tiff",
                "image/webp",
                "image/heic",
                "video/mp4",
                "video/x-msvideo",
                "video/x-matroska",
                "video/quicktime",
                "video/x-flv",
                "video/x-ms-wmv",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "toggle": True, "budget": {"max": 262144}},
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "kimi-k3.1-pro": {
        "name": "Kimi K3.1 Pro",
        "type": "chat",
        "limit": {"context": 1048576, "output": 1048576},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "image/bmp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "default": {"type": "effort", "value": "max"},
                "effort": ["low", "high", "max"],
            },
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "iceman-contributor-free": {
        "name": "Iceman Contributor Free",
        "type": "chat",
        "limit": {"context": 262144, "output": 131072},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True},
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_details"},
                "capabilities": {"tools": {"updates": [], "async": False}},
            }
        },
        "recommended_api": "chat-completions",
    },
    "gemini-4-argon": {
        "name": "Gemini 4 Argon",
        "type": "chat",
        "limit": {"context": 1048576, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/png",
                "image/jpeg",
                "image/webp",
                "image/heic",
                "image/heif",
                "video/mp4",
                "video/mpeg",
                "video/mov",
                "video/avi",
                "video/x-flv",
                "video/mpg",
                "video/webm",
                "video/wmv",
                "video/3gpp",
                "audio/wav",
                "audio/mp3",
                "audio/aiff",
                "audio/aac",
                "audio/ogg",
                "audio/flac",
                "audio/mpeg",
                "audio/m4a",
                "audio/l16",
                "audio/opus",
                "audio/alaw",
                "audio/mulaw",
                "audio/webm",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "medium", "high"]},
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "generate-content": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            },
            "interactions": {
                "capabilities": {
                    "system_updates": True,
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": ["add", "remove", "replace"],
                        "async": False,
                    },
                }
            },
        },
        "recommended_api": "interactions",
    },
    "hy4": {
        "name": "Hy4",
        "type": "chat",
        "limit": {"context": 1048576, "input": 983040, "output": 65536},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/webp", "image/gif"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["none", "high"]},
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {"tools": {"updates": [], "async": False}},
            }
        },
        "recommended_api": "chat-completions",
    },
    "qwen4-max": {
        "name": "Qwen4 Max",
        "type": "chat",
        "limit": {"context": 1000000, "output": 262144},
        "modalities": {
            "input": [
                "text",
                "image/bmp",
                "image/jpeg",
                "image/png",
                "image/tiff",
                "image/webp",
                "image/heic",
                "video/mp4",
                "video/x-msvideo",
                "video/x-matroska",
                "video/quicktime",
                "video/x-flv",
                "video/x-ms-wmv",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "high", "xhigh"],
                "budget": {"max": 262144},
            },
            "cache": {"implicit": True, "explicit": {"ttl": ["5m", "1h"]}},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "messages": {
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "tool"],
                        "updates": [],
                        "async": False,
                    }
                }
            }
        },
        "recommended_api": "messages",
    },
    "longcat-2.5": {
        "name": "LongCat-2.5",
        "type": "chat",
        "limit": {"context": 1000000, "output": 262144},
        "modalities": {
            "input": ["text", "image/png", "image/jpeg", "image/webp", "image/gif"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "toggle": True},
            "temperature": False,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {"tools": {"updates": [], "async": False}},
            }
        },
        "recommended_api": "chat-completions",
    },
    "step-5": {
        "name": "Step 5",
        "type": "chat",
        "limit": {"context": 1000000, "input": 1000000, "output": 65536},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "video/quicktime",
                "video/x-matroska",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {"tools": {"updates": [], "async": False}},
            }
        },
        "recommended_api": "chat-completions",
    },
    "hy4-flash": {
        "name": "Hy4 flash",
        "type": "chat",
        "limit": {"context": 1048576, "input": 983040, "output": 65536},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/webp", "image/gif"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["none", "high"]},
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {"tools": {"updates": [], "async": False}},
            }
        },
        "recommended_api": "chat-completions",
    },
    "beam-contributor": {
        "name": "Beam Contributor",
        "type": "chat",
        "limit": {"context": 1048576, "output": 131072},
        "modalities": {"input": ["text"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "strict": True,
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "glm-5.4": {
        "name": "GLM-5.4",
        "type": "chat",
        "limit": {"context": 1000000, "output": 131072},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "application/pdf"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "high", "max"]},
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {"choice": ["auto"], "updates": [], "async": False}
                },
            }
        },
        "recommended_api": "chat-completions",
    },
    "minimax-m4": {
        "name": "MiniMax M4",
        "type": "chat",
        "limit": {"context": 1000000, "output": 262144},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "video/x-msvideo",
                "video/quicktime",
                "video/x-matroska",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "default": {"type": "effort", "value": "max"},
                "effort": ["low", "medium", "high", "xhigh", "max"],
            },
            "cache": {"implicit": {"min_tokens": 512}},
            "temperature": False,
            "top_p": False,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {"choice": ["auto"], "updates": [], "async": False}
                },
            },
            "messages": {
                "capabilities": {
                    "system_updates": True,
                    "tools": {"choice": ["auto"], "updates": [], "async": False},
                }
            },
        },
        "recommended_api": "chat-completions",
    },
    "subq-savant-1.4-free": {
        "name": "SubQ Savant 1.4 Free",
        "type": "chat",
        "limit": {"context": 4194304, "output": 4194304},
        "modalities": {
            "input": [
                "text",
                "image/png",
                "image/jpeg",
                "image/webp",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "default": {"type": "effort", "value": "high"},
                "effort": ["low", "high", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": False,
            "top_p": True,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "responses": {
                "capabilities": {
                    "tools": {"choice": ["auto", "none"], "updates": [], "async": False}
                }
            }
        },
        "recommended_api": "responses",
    },
    "muse-ember-1.1-free": {
        "name": "Muse Ember 1.1 Free",
        "type": "chat",
        "limit": {"context": 1048576, "output": 270000},
        "modalities": {
            "input": [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "application/pdf",
            ],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "effort": ["minimal", "low", "medium", "high", "xhigh", "max"],
            },
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": False,
            "system_updates": False,
            "effort_updates": False,
        },
        "api": {
            "responses": {"capabilities": {"tools": {"updates": [], "async": False}}}
        },
        "recommended_api": "responses",
    },
    "deepseek-v4.1-flash-fast": {
        "name": "DeepSeek V4.1 Flash 1214 Fast",
        "type": "chat",
        "limit": {"context": 1000000, "output": 384000},
        "modalities": {
            "input": ["text", "image/jpeg", "image/png", "image/gif", "image/webp"],
            "output": ["text"],
        },
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {
                "supported": True,
                "toggle": True,
                "effort": ["low", "high", "max"],
            },
            "cache": {"implicit": True},
            "structured_output": True,
            "temperature": True,
            "top_p": True,
            "top_k": True,
            "system_updates": True,
            "effort_updates": False,
        },
        "api": {
            "chat-completions": {
                "compatibility": {"reasoning_field": "reasoning_content"},
                "capabilities": {
                    "tools": {
                        "choice": ["auto", "none", "required", "tool"],
                        "updates": [],
                        "async": False,
                    }
                },
            }
        },
        "recommended_api": "chat-completions",
    },
}

# The provider identifier retains its historical Zen spelling.
OPENCODE_ZEN_MODEL_METADATA = OPENCODE_CONSOLE_MODEL_METADATA

# The recommendation selects the native protocol even when a model offers more
# than one API (for example Go minimax-m4 recommends chat-completions).
OPENCODE_ZEN_MODEL_PROTOCOLS = {
    model: OPENCODE_API_PROTOCOLS[metadata["recommended_api"]]
    for model, metadata in OPENCODE_CONSOLE_MODEL_METADATA.items()
}
OPENCODE_GO_MODEL_PROTOCOLS = {
    model: OPENCODE_API_PROTOCOLS[metadata["recommended_api"]]
    for model, metadata in OPENCODE_GO_MODEL_METADATA.items()
}

OPENCODE_ZEN_LEGACY_MODEL_PROTOCOLS = {
    "big-pickle": "openai_chat",
    "mimo-v2.6-flash-free": "openai_chat",
    "deepseek-v4.1-flash-free": "openai_chat",
    "glm-5.3-flash-free": "openai_chat",
    "claude-fable-5": "anthropic_messages",
    "claude-fable-5-1": "anthropic_messages",
    "claude-haiku-4-5": "anthropic_messages",
    "claude-haiku-5-5": "anthropic_messages",
    "claude-opus-4-5": "anthropic_messages",
    "claude-opus-4-6": "anthropic_messages",
    "claude-opus-4-7": "anthropic_messages",
    "claude-opus-4-8": "anthropic_messages",
    "claude-opus-5": "anthropic_messages",
    "claude-opus-5-5": "anthropic_messages",
    "claude-sonnet-4-5": "anthropic_messages",
    "claude-sonnet-4-6": "anthropic_messages",
    "claude-sonnet-5": "anthropic_messages",
    "claude-sonnet-5-5": "anthropic_messages",
    "deepseek-v4.1-flash": "openai_chat",
    "deepseek-v4-pro": "openai_chat",
    "gemini-3.5-flash": "google_generative",
    "gemini-3.5-flash-lite": "google_generative",
    "gemini-3.6-flash": "google_generative",
    "gemini-3.7-flash": "google_generative",
    "gemini-3.8-flash": "google_generative",
    "gemini-4-argon": "google_generative",
    "glm-5": "openai_chat",
    "glm-5.1": "openai_chat",
    "glm-5.2": "openai_chat",
    "glm-5.3": "openai_chat",
    "glm-5.3-flash": "openai_chat",
    "gpt-5": "openai_responses",
    "gpt-5-codex": "openai_responses",
    "gpt-5-nano": "openai_responses",
    "gpt-5.1": "openai_responses",
    "gpt-5.1-codex": "openai_responses",
    "gpt-5.1-codex-max": "openai_responses",
    "gpt-5.1-codex-mini": "openai_responses",
    "gpt-5.2": "openai_responses",
    "gpt-5.2-codex": "openai_responses",
    "gpt-5.3-codex": "openai_responses",
    "gpt-5.3-codex-spark": "openai_responses",
    "gpt-5.4": "openai_responses",
    "gpt-5.4-mini": "openai_responses",
    "gpt-5.4-nano": "openai_responses",
    "gpt-5.4-pro": "openai_responses",
    "gpt-5.5": "openai_responses",
    "gpt-5.5-pro": "openai_responses",
    "gpt-5.6-luna": "openai_responses",
    "gpt-5.6-sol": "openai_responses",
    "gpt-6-astra": "openai_responses",
    "gpt-6-sol": "openai_responses",
    "gpt-6.1-sol": "openai_responses",
    "gpt-6-luna": "openai_responses",
    "gpt-5.6-terra": "openai_responses",
    "grok-4.5": "openai_responses",
    "grok-4.6": "openai_responses",
    "grok-4.7": "openai_responses",
    "grok-build-0.1": "openai_responses",
    "kimi-k2.5": "openai_chat",
    "kimi-k2.6": "openai_chat",
    "kimi-k2.7-code": "openai_chat",
    "kimi-k3": "openai_chat",
    "minimax-m2.5": "openai_chat",
    "minimax-m2.7": "openai_chat",
    "minimax-m3": "openai_chat",
    "muse-spark-1.2": "openai_responses",
    "muse-spark-1.3": "openai_responses",
    "muse-wonder-1.0": "openai_responses",
    "mistral-large-4": "openai_chat",
    "qwen3.5-plus": "anthropic_messages",
    "qwen3.6-plus": "anthropic_messages",
    "qwen3.8-flash": "anthropic_messages",
    "qwen3.8-max": "openai_chat",
    "longcat-2.5-free": "openai_chat",
    "iceman-free": "openai_chat",
    "inkling-2-small-free": "openai_chat",
    "beam-free": "openai_chat",
    "flint-40b-free": "openai_chat",
    "nemotron-3.5-super-vl-free": "openai_chat",
    "nemotron-3.5-lightning-free": "openai_chat",
    "muse-ember-1.0": "openai_responses",
    "claude-fable-5-2": "anthropic_messages",
    "minimax-m3.1-flash-free": "openai_chat",
    "gemini-4-carbon": "google_generative",
    "gemini-4-hydrogen": "google_generative",
}

OPENCODE_GO_LEGACY_MODEL_PROTOCOLS = {
    "deepseek-v4.1-flash": "openai_chat",
    "deepseek-v4-pro": "openai_chat",
    "glm-5.2": "openai_chat",
    "glm-5.3": "openai_chat",
    "grok-4.7": "openai_responses",
    "muse-spark-1.2-contributor": "openai_responses",
    "muse-spark-1.3-contributor": "openai_responses",
    "glm-5.3-flash": "openai_chat",
    "gpt-5.6-luna": "openai_responses",
    "gpt-6-luna": "openai_responses",
    "claude-haiku-5-5": "anthropic_messages",
    "hy3": "openai_chat",
    "hy4-preview": "openai_chat",
    "kimi-k2.7-code": "openai_chat",
    "kimi-k3": "openai_chat",
    "mimo-v2.6-flash": "openai_chat",
    "mimo-v2.6-pro": "openai_chat",
    "minimax-m3": "anthropic_messages",
    "minimax-m3.1-flash": "openai_chat",
    "longcat-2.0": "openai_chat",
    "step-5-preview": "openai_chat",
    "beam-free": "openai_chat",
    "qwen3.8-max": "anthropic_messages",
    "qwen3.8-flash": "anthropic_messages",
    "qwen3.7-plus": "anthropic_messages",
    "kimi-k3.1-pro": "openai_chat",
    "iceman-contributor-free": "openai_chat",
    "gemini-4-argon": "google_generative",
    "hy4": "openai_chat",
    "longcat-2.5-free": "openai_chat",
}

# Routes retired after the frozen historical migration catalog. These are not
# current choices and must not alter the 2026-11-15 migration input above.
OPENCODE_ZEN_RETIRED_MODEL_PROTOCOLS = {
    "seaglass-alpha-free": "openai_chat",
    "tinsel-alpha-free": "openai_responses",
}
OPENCODE_GO_RETIRED_MODEL_PROTOCOLS = {}
