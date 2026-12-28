"""
Tests for singleton management in api_manager module.

This module tests singleton functionality including:
- Creating singleton on first call
- Returning same instance on subsequent calls
- Thread safety
"""

import threading
import time

import pytest

import whisperbridge.core.api_manager as api_manager_mod
from whisperbridge.core.api_manager import get_api_manager


@pytest.fixture
def reset_singleton():
    """Fixture to reset the singleton state before and after each test."""
    # Store original state
    orig_api_manager = api_manager_mod._api_manager
    
    # Reset
    api_manager_mod._api_manager = None
    
    yield
    
    # Restore
    api_manager_mod._api_manager = orig_api_manager


class TestGetAPIManager:
    """Tests for get_api_manager function."""

    def test_get_api_manager_creates_singleton(self, reset_singleton):
        """Test that get_api_manager creates singleton on first call."""
        # Act
        manager = get_api_manager()

        # Assert
        assert isinstance(manager, api_manager_mod.APIManager)
        assert api_manager_mod._api_manager is manager

    def test_get_api_manager_returns_same_instance(self, reset_singleton):
        """Test that repeated calls return same instance."""
        # Act
        manager1 = get_api_manager()
        manager2 = get_api_manager()

        # Assert
        assert manager1 is manager2

    def test_get_api_manager_thread_safety(self, reset_singleton, mocker):
        """Concurrent callers create exactly one shared singleton instance."""
        instances = []
        errors = []
        factory_lock = threading.Lock()
        factory_calls = 0

        def slow_factory(config):
            nonlocal factory_calls
            with factory_lock:
                factory_calls += 1
            time.sleep(0.01)
            return object()

        mocker.patch.object(api_manager_mod, "APIManager", side_effect=slow_factory)
        barrier = threading.Barrier(10)

        def get_manager():
            try:
                barrier.wait()
                manager = get_api_manager()
                instances.append(manager)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=get_manager) for _ in range(10)]
        for thread in threads:
            thread.start()

        for t in threads:
            t.join()

        # Assert
        assert len(errors) == 0, f"Thread safety errors: {errors}"
        assert len(instances) == 10
        assert all(inst is instances[0] for inst in instances)
        assert factory_calls == 1
