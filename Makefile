PYTHON ?= /usr/bin/python3
EXTENSIONS ?= $(HOME)/.local/share/nautilus-python/extensions

.PHONY: test install uninstall

test:
	$(PYTHON) -m unittest discover -s tests -t . $(TESTFLAGS)

install:
	install -d $(EXTENSIONS)/nautilus_versions_lib/backends
	install -m 644 nautilus_versions.py $(EXTENSIONS)/
	install -m 644 nautilus_versions_lib/*.py $(EXTENSIONS)/nautilus_versions_lib/
	install -m 644 nautilus_versions_lib/backends/*.py $(EXTENSIONS)/nautilus_versions_lib/backends/
	install -d $(EXTENSIONS)/nautilus_versions_lib/po
	install -m 644 nautilus_versions_lib/po/*.po $(EXTENSIONS)/nautilus_versions_lib/po/
	@echo "Restart Nautilus with: nautilus -q"

uninstall:
	rm -rf $(EXTENSIONS)/nautilus_versions.py $(EXTENSIONS)/nautilus_versions_lib
