# -*- coding: utf-8 -*-
from odoo import api, Command, fields, models, _
from odoo.exceptions import ValidationError

from .contrato_item import (
    ITEM_ROLE_SELECTION,
    OPERATION_TYPE_SELECTION,
    PORTAL_INPUT_TYPE_SELECTION,
    PORTAL_MOMENTO_SELECTION,
    get_unit_label_for_role,
)

# Mapas de compatibilidad para valores antiguos guardados en PostgreSQL
LEGACY_ITEM_ROLE_MAP = {
    'tope_km': 'param_tope_km',
    'param_almuerzo': 'descuento_tiempo',
    'param_horas_dia': 'informativo',
}
LEGACY_PORTAL_MOMENTO_MAP = {
    'ambos': 'cualquier_momento',
}
VALID_ITEM_ROLES = {key for key, _label in ITEM_ROLE_SELECTION}
VALID_OPERATION_TYPES = {key for key, _label in OPERATION_TYPE_SELECTION}
VALID_PORTAL_MOMENTOS = {key for key, _label in PORTAL_MOMENTO_SELECTION}
VALID_PORTAL_INPUTS = {key for key, _label in PORTAL_INPUT_TYPE_SELECTION}


def _normalize_item_role(role_value):
    """Garantiza que item_role sea siempre una opción válida del campo Selection."""
    mapped = LEGACY_ITEM_ROLE_MAP.get(role_value, role_value)
    return mapped if mapped in VALID_ITEM_ROLES else 'concepto_valor'


def _normalize_operation_type(op_value, normalized_role):
    """Garantiza que operation_type tenga un valor válido coherente con el rol del ítem."""
    if op_value in VALID_OPERATION_TYPES:
        return op_value
    if normalized_role == 'descuento_tiempo':
        return 'mermar'
    if normalized_role in ('informativo', 'param_tope_km', 'flag_trayecto_especial'):
        return 'informativo'
    return 'sumar'


def _normalize_portal_momento(momento_value):
    """Convierte valores legacy como 'ambos' a 'cualquier_momento' y evita errores de Selection."""
    mapped = LEGACY_PORTAL_MOMENTO_MAP.get(momento_value, momento_value)
    return mapped if mapped in VALID_PORTAL_MOMENTOS else 'en_jornada'


def _normalize_portal_input_type(input_value):
    """Garantiza que portal_input_type sea siempre una opción válida."""
    return input_value if input_value in VALID_PORTAL_INPUTS else 'aplica_y_valor'


class GestionContratoTarifa(models.Model):
    """Fila dinámica de ítem dentro de cada Contrato (sin columnas tarifarias fijas)."""
    _name = 'gestion.contrato.tarifa'
    _description = 'Ítem Configurado en el Contrato'
    _order = 'sequence asc, id asc'

    sequence = fields.Integer(string='Orden', default=10)
    contrato_id = fields.Many2one(
        comodel_name='gestion.contrato',
        string='Contrato',
        required=True,
        ondelete='cascade',
    )
    item_id = fields.Many2one(
        comodel_name='gestion.contrato.item',
        string='Ítem',
        ondelete='restrict',
        help='Selecciona un ítem de Configuración o crea uno nuevo directamente.',
    )
    name = fields.Char(
        string='Descripción del Ítem',
        compute='_compute_name',
        store=True,
        readonly=False,
        required=True,
    )
    code = fields.Char(
        string='Código',
        related='item_id.code',
        readonly=True,
    )
    item_role = fields.Selection(
        selection=ITEM_ROLE_SELECTION,
        string='Tipo de Cálculo / Uso',
        default='concepto_valor',
        required=True,
    )
    operation_type = fields.Selection(
        selection=OPERATION_TYPE_SELECTION,
        string='Operación',
        default='sumar',
        required=True,
        help='Define si este ítem Suma (+), Merma/Resta (-) o es Solo Informativo (0).',
    )
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        related='contrato_id.company_id.currency_id',
        readonly=True,
    )
    unit_value = fields.Float(
        string='Valor / Tarifa',
        digits=(12, 2),
        default=0.0,
        help='Monto o cantidad según la Unidad indicada al lado (Pesos, Horas o Km).',
    )
    unit_label = fields.Char(
        string='Unidad',
        compute='_compute_unit_label',
        help='Muestra si el campo Valor / Tarifa corresponde a Pesos ($), Horas o Kilómetros.',
    )

    # Control de aparición en el portal móvil del conductor (/planilla)
    show_in_portal = fields.Boolean(
        string='En Portal',
        default=False,
        help='Si está activo, el conductor verá este ítem en la App móvil /planilla.',
    )
    portal_momento = fields.Selection(
        selection=PORTAL_MOMENTO_SELECTION,
        string='Momento Portal',
        default='en_jornada',
        required=True,
    )
    portal_input_type = fields.Selection(
        selection=PORTAL_INPUT_TYPE_SELECTION,
        string='Entrada Portal',
        default='aplica_y_valor',
        required=True,
    )
    portal_required = fields.Boolean(string='Obligatorio', default=False)
    portal_value_label = fields.Char(string='Etiqueta Valor', default='Valor / Cantidad')
    portal_value_placeholder = fields.Char(string='Ayuda Valor', default='Ej: 15000')
    notes = fields.Char(string='Observaciones')
    active = fields.Boolean(string='Activo', default=True)

    @api.depends('item_role')
    def _compute_unit_label(self):
        for rec in self:
            rec.unit_label = get_unit_label_for_role(rec.item_role)

    @api.depends('item_id', 'item_id.name')
    def _compute_name(self):
        for rec in self:
            if rec.item_id:
                rec.name = rec.item_id.name
            elif not rec.name:
                rec.name = _('Ítem sin nombre')

    @api.onchange('item_id')
    def _onchange_item_id(self):
        """Autocompleta operación, tipo de cálculo y configuración de portal validando valores legacy."""
        if not self.item_id:
            return
        it = self.item_id
        safe_role = _normalize_item_role(it.item_role)
        safe_op = _normalize_operation_type(it.operation_type, safe_role)
        self.name = it.name
        self.item_role = safe_role
        self.operation_type = safe_op
        if not self.unit_value and it.default_value:
            self.unit_value = it.default_value
        self.show_in_portal = it.show_in_portal
        self.portal_momento = _normalize_portal_momento(it.portal_momento)
        self.portal_input_type = _normalize_portal_input_type(it.portal_input_type)
        self.portal_required = it.portal_required
        self.portal_value_label = it.portal_value_label or 'Valor / Cantidad'
        self.portal_value_placeholder = it.portal_value_placeholder or ''

    @api.model_create_multi
    def create(self, vals_list):
        Item = self.env['gestion.contrato.item']
        for vals in vals_list:
            if vals.get('item_id'):
                it = Item.browse(vals['item_id'])
                if it.exists():
                    safe_role = _normalize_item_role(vals.get('item_role') or it.item_role)
                    safe_op = _normalize_operation_type(vals.get('operation_type') or it.operation_type, safe_role)
                    vals.setdefault('name', it.name)
                    vals['item_role'] = safe_role
                    vals['operation_type'] = safe_op
                    if 'unit_value' not in vals and it.default_value:
                        vals['unit_value'] = it.default_value
                    vals.setdefault('show_in_portal', it.show_in_portal)
                    vals['portal_momento'] = _normalize_portal_momento(vals.get('portal_momento') or it.portal_momento)
                    vals['portal_input_type'] = _normalize_portal_input_type(vals.get('portal_input_type') or it.portal_input_type)
                    vals.setdefault('portal_required', it.portal_required)
                    vals.setdefault('portal_value_label', it.portal_value_label or 'Valor / Cantidad')
                    vals.setdefault('portal_value_placeholder', it.portal_value_placeholder or '')
            else:
                if 'item_role' in vals:
                    vals['item_role'] = _normalize_item_role(vals['item_role'])
                if 'portal_momento' in vals:
                    vals['portal_momento'] = _normalize_portal_momento(vals['portal_momento'])
                if 'portal_input_type' in vals:
                    vals['portal_input_type'] = _normalize_portal_input_type(vals['portal_input_type'])
        return super().create(vals_list)


class GestionContratoScheduleAndHelpers(models.Model):
    """Agrega horario fijo base (Hora Inicio / Hora Fin) y Horas Base Día editables en la cabecera del Contrato."""
    _inherit = 'gestion.contrato'

    jornada_hora_inicio = fields.Float(
        string='Hora Inicio Pactada',
        default=6.0,
        tracking=True,
        help='Hora de referencia de inicio de la jornada (formato 24h, ej. 06:00).',
    )
    jornada_hora_fin = fields.Float(
        string='Hora Fin Pactada',
        default=15.0,
        tracking=True,
        help='Hora de referencia de fin de la jornada (formato 24h, ej. 15:00).',
    )
    jornada_horas_base = fields.Float(
        string='Horas Base Día (Jornada Fija)',
        compute='_compute_jornada_horas_base',
        store=True,
        readonly=False,
        digits=(6, 2),
        tracking=True,
        help='Tope de horas ordinarias diarias para el cálculo de la planilla (ej. 08:00). Puedes editarlo manualmente.',
    )

    @api.depends(
        'jornada_hora_inicio',
        'jornada_hora_fin',
        'tarifa_ids.active',
        'tarifa_ids.item_role',
        'tarifa_ids.operation_type',
        'tarifa_ids.show_in_portal',
        'tarifa_ids.unit_value',
    )
    def _compute_jornada_horas_base(self):
        """Calcula automáticamente las horas base del día, permitiendo sobreescritura manual (readonly=False)."""
        for rec in self:
            start = rec.jornada_hora_inicio or 0.0
            end = rec.jornada_hora_fin or 0.0
            gross = (end - start) if end >= start else ((24.0 - start) + end)
            fixed_merma = rec.get_fixed_time_deduction_hours()
            rec.jornada_horas_base = round(max(0.0, gross - fixed_merma), 2)

    @api.constrains('jornada_hora_inicio', 'jornada_hora_fin', 'jornada_horas_base')
    def _check_jornada_horas(self):
        for rec in self:
            if not (0.0 <= (rec.jornada_hora_inicio or 0.0) <= 24.0) or not (0.0 <= (rec.jornada_hora_fin or 0.0) <= 24.0):
                raise ValidationError(_('La Hora Inicio Pactada y la Hora Fin Pactada deben estar entre 00:00 y 24:00.'))
            if (rec.jornada_horas_base or 0.0) < 0.0 or (rec.jornada_horas_base or 0.0) > 24.0:
                raise ValidationError(_('Las Horas Base Día deben estar entre 00:00 y 24:00.'))

    def get_fixed_time_deduction_hours(self):
        """Suma las horas a mermar automáticamente por regla fija del contrato (show_in_portal = False)."""
        self.ensure_one()
        fixed_lines = self.tarifa_ids.filtered(
            lambda t: t.active and not t.show_in_portal and t.item_role == 'descuento_tiempo' and t.operation_type == 'mermar'
        )
        return round(sum(fixed_lines.mapped('unit_value')), 2)

    def get_param_hours_day(self):
        """Devuelve la guía de horas ordinarias fijas del día (por defecto 8.0 h)."""
        self.ensure_one()
        return self.jornada_horas_base if (self.jornada_horas_base and self.jornada_horas_base > 0) else 8.0

    def get_param_km_threshold(self):
        """Devuelve el tope de kilómetros incluidos en el contrato (0 si no existe)."""
        self.ensure_one()
        line = self.tarifa_ids.filtered(lambda t: t.active and t.item_role == 'param_tope_km')[:1]
        return line.unit_value if (line and line.unit_value > 0) else 0.0

    def action_load_catalog_items(self):
        """Agrega al contrato los ítems activos del catálogo de Configuración normalizando valores válidos."""
        Catalog = self.env['gestion.contrato.item'].search([('active', '=', True)], order='sequence asc, id asc')
        for contrato in self:
            existing_ids = set(contrato.tarifa_ids.mapped('item_id').ids)
            commands = []
            for it in Catalog:
                if it.id not in existing_ids:
                    safe_role = _normalize_item_role(it.item_role)
                    safe_op = _normalize_operation_type(it.operation_type, safe_role)
                    commands.append(Command.create({
                        'sequence': it.sequence,
                        'item_id': it.id,
                        'name': it.name,
                        'item_role': safe_role,
                        'operation_type': safe_op,
                        'unit_value': it.default_value,
                        'show_in_portal': it.show_in_portal,
                        'portal_momento': _normalize_portal_momento(it.portal_momento),
                        'portal_input_type': _normalize_portal_input_type(it.portal_input_type),
                        'portal_required': it.portal_required,
                        'portal_value_label': it.portal_value_label or 'Valor / Cantidad',
                        'portal_value_placeholder': it.portal_value_placeholder or '',
                    }))
            if commands:
                contrato.write({'tarifa_ids': commands})
        return True
