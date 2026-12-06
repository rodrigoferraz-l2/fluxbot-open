.PHONY: test test-all test-fallback

test:
	python3 -m pytest tests/ -v

test-fallback:
	python3 scripts/testar_fallback_h1.py

test-all: test test-fallback
	@echo "\n✅ Todos os testes passaram — automáticos + manuais"
