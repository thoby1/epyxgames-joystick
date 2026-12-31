"""Build the joystick patch directly from the original cartridge."""

from . import exit_control, menus
from .cartridge import Cartridge


def build(original):
    cart = Cartridge(original)
    menus.install(cart)
    exit_control.install(cart)
    cart.cache_menu()
    return bytes(cart.data)
