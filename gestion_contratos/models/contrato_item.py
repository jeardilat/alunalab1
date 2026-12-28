# -*- coding: utf-8 -*-
from odoo import api, fields, models


OPERATION_TYPE_SELECTION = [
    ('sumar', 'Sumar (+)'),
    ('mermar', 'Mermar / Restar (-)'),
    ('informativo', 'Solo Informativo (0)'),
]

ITEM_ROLE_SELECTION = [
    ('concepto_valor', 'Concepto / Viático / Descuento ($)'),
    ('descuento_tiempo', 'Tiempo de Almuerzo / Merma (Horas)'),
    ('informativo', 'Solo Informativo / Operativo'),
    ('hora_ordinaria', 'Tarifa × Hora Ordinaria'),
    ('hora_extra', 'Tarifa × Hora Extra'),
    ('hora_especial', 'Tarifa × Hora Especial (Nocturna / Festiva)'),
    ('tarifa_fija', 'Tarifa Fija por Día / Trayecto'),
    ('km_extra', 'Tarifa × Km Adicional (> Tope)'),
    ('param_tope_km', 'Parámetro: Tope Km Incluidos'),
    ('flag_trayecto_especial', 'Indicador: ¿Trayecto Especial?'),
]

PORTAL_MOMENTO_SELECTION = [
    ('inicio', 'Al Iniciar Labor'),
    ('en_jornada', 'Durante la Jornada (Desayuno, Almuerzo, etc.)'),
    ('fin', 'Al Finalizar Labor'),
    ('cualquier_momento', 'En Cualquier Momento (Inicio, Jornada o Fin)'),
]

PORTAL_INPUT_TYPE_SELECTION = [
    ('aplica_no_aplica', 'Aplica / No Aplica'),
    ('aplica_y_valor', 'Aplica / No Aplica + Valor'),
    ('valor_numerico', 'Valor Numérico ($ o Cantidad)'),
    ('texto', 'Texto / Detalle'),
]

USAGE_SCOPE_SELECTION = [
    ('portal', 'Portal Conductor'),
    ('interno', 'Solo Cálculo Interno'),
]

# Parámetro ajustable: etiqueta visual de unidad según el Tipo de Cálculo elegido
UNIT_LABEL_BY_ROLE = {
    'hora_ordinaria': '$ / Hora',
    'hora_extra': '$ / Hora',
    'hora_especial': '$ / Hora',
    'tarifa_fija': 'Pesos ($)',
    'concepto_valor': 'Pesos ($)',
    'km_extra': '$ / Km',
    'descuento_tiempo': 'Horas',
    'param_tope_km': 'Km',
    'informativo': 'No suma ($)',
    'flag_trayecto_especial': 'Sí / No',
}


def get_unit_label_for_role(item_role):
    """Devuelve la etiqueta legible de unidad según el tipo de cálculo del ítem."""
    return UNIT_LABEL_BY_ROLE.get(item_role, 'Pesos ($)')


class GestionContratoItem(models.Model):
    """Catálogo maestro (Configuración) donde se crean los ítems, su signo (+ / -) y si aparecen en el portal."""
    _name = 'gestion.contrato.item'
    _description = 'Catálogo de Ítems de Contrato y Portal'
    _order = 'sequence asc, id asc'

    sequence = fields.Integer(string='Orden', default=10)
    code = fields.Char(string='Código', help='Código interno opcional (ej. DESAYUNO, ALMUERZO, HORA_ORD).')
    name = fields.Char(string='Nombre del Ítem', required=True)
    item_role = fields.Selection(
        selection=ITEM_ROLE_SELECTION,
        string='Tipo de Cálculo / Uso',
        required=True,
        default='concepto_valor',
        help='Define si el ítem multiplica horas, suma/resta pesos, descuenta horas o solo informa.',
    )
    operation_type = fields.Selection(
        selection=OPERATION_TYPE_SELECTION,
        string='Operación',
        required=True,
        default='sumar',
        help='Indica si este ítem Suma (+), Merma/Resta (-) o es Solo Informativo (0).',
    )
    default_value = fields.Float(
        string='Valor Base Sugerido',
        digits=(12, 2),
        default=0.0,
        help='Valor sugerido al agregar este ítem a un contrato (pesos, horas o km según la Unidad).',
    )
    unit_label = fields.Char(
        string='Unidad',
        compute='_compute_unit_label',
        help='Indica automáticamente si el valor corresponde a Pesos ($), Horas o Kilómetros.',
    )
    show_in_portal = fields.Boolean(
        string='Ir al Portal Conductor',
        default=False,
        help='Activa este interruptor para que el ítem aparezca en la App móvil /planilla y el conductor lo diligencie.',
    )
    usage_scope = fields.Selection(
        selection=USAGE_SCOPE_SELECTION,
        string='Destino',
        compute='_compute_usage_scope',
        store=True,
    )
    portal_momento = fields.Selection(
        selection=PORTAL_MOMENTO_SELECTION,
        string='Momento en Portal',
        default='en_jornada',
        required=True,
    )
    portal_input_type = fields.Selection(
        selection=PORTAL_INPUT_TYPE_SELECTION,
        string='Entrada en Portal',
        default='aplica_y_valor',
        required=True,
    )
    portal_required = fields.Boolean(
        string='Obligatorio en Portal',
        default=False,
    )
    portal_value_label = fields.Char(
        string='Etiqueta del Valor',
        default='Valor / Cantidad',
    )
    portal_value_placeholder = fields.Char(
        string='Texto de Ayuda',
        default='Ej: 15000',
    )
    active = fields.Boolean(string='Activo', default=True)

    @api.depends('item_role')
    def _compute_unit_label(self):
        for rec in self:
            rec.unit_label = get_unit_label_for_role(rec.item_role)

    @api.depends('show_in_portal')
    def _compute_usage_scope(self):
        for rec in self:
            rec.usage_scope = 'portal' if rec.show_in_portal else 'interno'

    @api.onchange('item_role')
    def _onchange_item_role(self):
        """Sugiere automáticamente la operación más habitual según el tipo de ítem."""
        for rec in self:
            if rec.item_role == 'descuento_tiempo':
                rec.operation_type = 'mermar'
            elif rec.item_role in ('informativo', 'param_tope_km', 'flag_trayecto_especial'):
                rec.operation_type = 'informativo'
                if rec.item_role in ('informativo', 'flag_trayecto_especial'):
                    rec.default_value = 0.0
            else:
                rec.operation_type = 'sumar'

    def write(self, vals):
        """Sincroniza cambios de visibilidad/operación hechos desde Configuración hacia las filas de los contratos."""
        res = super().write(vals)
        sync_fields = (
            'operation_type', 'show_in_portal', 'portal_momento', 'portal_input_type',
            'portal_required', 'portal_value_label', 'portal_value_placeholder',
        )
        to_sync = {k: vals[k] for k in sync_fields if k in vals}
        if to_sync:
            lines = self.env['gestion.contrato.tarifa'].sudo().search([('item_id', 'in', self.ids)])
            if lines:
                lines.write(to_sync)
        return res
