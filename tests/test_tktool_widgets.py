# -*- coding: utf-8 -*-
"""
Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-02-28

Purpose: Validate Tk widget helper object creation and base mixin behaviour.
"""

import unittest
import tkinter as tk
from unittest import mock

from jsktoolbox.tktool.widgets import (
    CreateToolTip,
    StatusBarTkFrame,
    StatusBarTtkFrame,
    VerticalScrolledTkFrame,
    VerticalScrolledTtkFrame,
)
from jsktoolbox.tktool.base import TkBase
from tkinter import ttk


class TestTkToolWidgets(unittest.TestCase):
    """Unit tests for Tk/ttk widget helper constructors."""

    root: tk.Tk

    @classmethod
    def setUpClass(cls) -> None:
        """Create shared Tk root for widget construction tests."""
        try:
            cls.root = tk.Tk()
            cls.root.withdraw()
        except Exception as ex:  # pragma: no cover - environment dependent
            raise unittest.SkipTest(f"Tk root unavailable: {ex}")

    @classmethod
    def tearDownClass(cls) -> None:
        """Destroy shared Tk root if it was created."""
        if hasattr(cls, "root"):
            try:
                cls.root.destroy()
            except Exception:
                pass

    def test_status_bar_tk_frame_creation(self) -> None:
        """Create StatusBarTkFrame and validate TkBase-backed properties."""
        widget = StatusBarTkFrame(self.root)
        self.assertIs(widget.master, self.root)
        self.assertIsInstance(widget.children, dict)
        widget.destroy()

    def test_status_bar_tk_frame_on_the_frame_creation(self) -> None:
        """Create StatusBarTkFrame and validate TkBase-backed properties."""
        frame = tk.Frame(self.root)
        widget = StatusBarTkFrame(frame)
        self.assertIs(widget.master, frame)
        self.assertIsInstance(widget.children, dict)
        widget.destroy()
        frame.destroy()

    def test_status_bar_ttk_frame_creation(self) -> None:
        """Create StatusBarTtkFrame and validate TkBase-backed properties."""
        widget = StatusBarTtkFrame(self.root)
        self.assertIs(widget.master, self.root)
        self.assertIsInstance(widget.children, dict)
        widget.destroy()

    def test_status_bar_ttk_frame_does_not_require_default_root(self) -> None:
        """Create StatusBarTtkFrame without relying on Tk default root lookup."""
        with mock.patch(
            "tkinter._get_default_root",
            side_effect=AssertionError("default root lookup should not happen"),
        ):
            widget = StatusBarTtkFrame(self.root)
        self.assertIs(widget.master, self.root)
        widget.destroy()

    def test_vertical_scrolled_tk_frame_creation(self) -> None:
        """Create VerticalScrolledTkFrame with valid interior container."""
        widget = VerticalScrolledTkFrame(self.root)
        self.assertIs(widget.master, self.root)
        self.assertIsInstance(widget.interior, tk.Frame)
        widget.destroy()

    def test_vertical_scrolled_ttk_frame_creation(self) -> None:
        """Create VerticalScrolledTtkFrame with valid interior container."""
        widget = VerticalScrolledTtkFrame(self.root)
        self.assertIs(widget.master, self.root)
        self.assertIsInstance(widget.interior, ttk.Frame)
        widget.destroy()

    def test_vertical_scrolled_mousewheel_binding_tag_reaches_children(self) -> None:
        """Add the frame binding tag to interior descendants for wheel events."""
        for frame_type in (VerticalScrolledTkFrame, VerticalScrolledTtkFrame):
            with self.subTest(frame_type=frame_type.__name__):
                widget = frame_type(self.root)
                child = tk.Label(widget.interior, text="child")
                child.pack()
                self.root.update_idletasks()
                widget._refresh_mousewheel_binding_tags()
                binding_tags = child.bindtags()
                self.assertTrue(
                    any(
                        tag.startswith("VerticalScrolledFrame_") for tag in binding_tags
                    )
                )
                child.destroy()
                widget.destroy()

    def test_vertical_scrolled_mousewheel_scrolls_and_breaks_event(self) -> None:
        """Scroll for Linux and modern wheel events, then stop propagation."""
        widget = VerticalScrolledTkFrame(self.root)
        event = mock.Mock(num=4, delta=0)
        with mock.patch.object(
            widget, "_update_scrollregion"
        ) as update, mock.patch.object(
            widget, "_has_vertical_overflow", return_value=True
        ), mock.patch.object(
            widget._canvas, "yview_scroll"
        ) as yview_scroll:
            result = widget._on_mousewheel(event)
        update.assert_called_once_with()
        yview_scroll.assert_called_once_with(-1, "units")
        self.assertEqual(result, "break")
        widget.destroy()

    def test_create_tooltip_creation_with_string(self) -> None:
        """Create tooltip manager bound to a Tk widget."""
        anchor = tk.Label(self.root, text="anchor")
        tooltip = CreateToolTip(anchor, text="tooltip")
        self.assertEqual(tooltip.text, "tooltip")
        anchor.destroy()

    def test_create_tooltip_creation_with_string_var(self) -> None:
        """Create tooltip manager with StringVar text source."""
        text_var = tk.StringVar(master=self.root, value="tooltip-var")
        anchor = tk.Label(self.root, text="anchor")
        tooltip = CreateToolTip(anchor, text=text_var)
        self.assertIs(tooltip.text, text_var)
        anchor.destroy()

    def test_children_property_accepts_widget_mapping(self) -> None:
        """Accept mapping with str keys and widget values."""
        widget = StatusBarTkFrame(self.root)
        child = tk.Frame(widget)
        widget.children = {"child": child}
        self.assertIn("child", widget.children)
        child.destroy()
        widget.destroy()


class _DummyTkBase(TkBase):
    """Test helper class for validating TkBase attribute contract."""


class TestTkBaseContract(unittest.TestCase):
    """Validate simple TkBase mixin behaviour with class variables."""

    def test_class_variables_are_declared(self) -> None:
        """Expose canonical Tk attributes with `None` defaults."""
        obj = _DummyTkBase()
        expected = (
            "_name",
            "_tkloaded",
            "_w",
            "_windowingsystem_cached",
            "child",
            "children",
            "master",
            "tk",
            "widgetName",
        )
        for key in expected:
            self.assertTrue(hasattr(obj, key))
            self.assertIsNone(getattr(obj, key))

    def test_assignment_to_declared_attribute_is_allowed(self) -> None:
        """Allow assignment to attributes declared by TkBase."""
        obj = _DummyTkBase()
        value = object()
        obj.master = value
        self.assertIs(obj.master, value)

    def test_dynamic_attribute_assignment_is_blocked(self) -> None:
        """Reject undeclared attributes via NoDynamicAttributes."""
        obj = _DummyTkBase()
        with self.assertRaises(AttributeError):
            obj.not_declared = "value"  # type: ignore[attr-defined]


# #[EOF]#######################################################################
