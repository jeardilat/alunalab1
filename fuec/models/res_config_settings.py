# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    """Extiende los ajustes de Odoo 19 para guardar la Resolución FUEC variable."""
    _inherit = 'res.config.settings'

    fuec_resolution_number = fields.Char(
        string='Resolución FUEC por defecto',
        config_parameter='fuec.resolution_number',
        help='Código de resolución habilitante que se cargará automáticamente en cada FUEC nuevo.',
    )
