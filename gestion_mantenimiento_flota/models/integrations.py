# -*- coding: utf-8 -*-
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from markupsafe import Markup, escape

from odoo import api, Command, fields, models, _
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

COLOMBIA_TZ = ZoneInfo('America/Bogota')


class GestionVehiculoMantenimientoInherit(models.Model):
    """Extiende gestion.vehiculo con resumen bimestral, control de bloqueo mecánico, alertas por km y acciones rápidas."""
    _inherit = 'gestion.vehiculo'

    mantenimiento_ids = fields.One2many(
        comodel_name='gestion.vehiculo.mantenimiento',
        inverse_name='expediente_id',
        string='Historial de Mantenimientos',
    )
    mantenimiento_count = fields.Integer(
        string='Mantenimientos',
        compute='_compute_maintenance_summary',
        store=True,
    )
    last_preventive_date = fields.Date(
        string='Último Preventivo Aprobado',
        compute='_compute_maintenance_summary',
        store=True,
    )
    next_preventive_date = fields.Date(
        string='Próximo Preventivo (Fecha)',
        compute='_compute_maintenance_summary',
        store=True,
    )
    last_preventive_odometer = fields.Float(
        string='Km Último Preventivo',
        compute='_compute_maintenance_summary',
        store=True,
        digits=(12, 0),
    )
    next_preventive_odometer = fields.Float(
        string='Próximo Preventivo (Km)',
        compute='_compute_maintenance_summary',
        store=True,
        digits=(12, 0),
    )
    km_to_next_preventive = fields.Float(
        string='Km Restantes Preventivo',
        compute='_compute_km_to_next_preventive',
        digits=(12, 0),
    )
    has_pending_corrective = fields.Boolean(
        string='Bloqueado por Correctivo / Falla en Vía',
        compute='_compute_maintenance_summary',
        store=True,
        help='True cuando existe un mantenimiento correctivo o reparación en vía sin aprobación de la empresa.',
    )
    preventive_status = fields.Selection(
        selection=[
            ('sin_registro', 'Sin Preventivo Registrado'),
            ('bloqueado_correctivo', 'Bloqueado (Correctivo Pendiente)'),
            ('vencido', 'Preventivo Vencido'),
            ('por_vencer', 'Preventivo Por Vencer'),
            ('al_dia', 'Al Día'),
        ],
        string='Estado Mantenimiento',
        compute='_compute_maintenance_summary',
        store=True,
    )

    @api.depends('next_preventive_odometer', 'vehicle_id.odometer')
    def _compute_km_to_next_preventive(self):
        for rec in self:
            if rec.next_preventive_odometer and rec.vehicle_id:
                rec.km_to_next_preventive = rec.next_preventive_odometer - (rec.vehicle_id.odometer or 0.0)
            else:
                rec.km_to_next_preventive = 0.0

    @api.depends(
        'mantenimiento_ids.state',
        'mantenimiento_ids.maintenance_type',
        'mantenimiento_ids.intervention_date',
        'mantenimiento_ids.next_due_date',
        'mantenimiento_ids.odometer',
        'mantenimiento_ids.next_due_km',
        'mantenimiento_ids.is_roadside_repair',
        'mantenimiento_ids.is_puncture_only',
    )
    def _compute_maintenance_summary(self):
        today_col = datetime.now(COLOMBIA_TZ).date()
        cfg = self.env['gestion.mantenimiento.config'].get_active_config()
        alert_days = cfg.alert_days_before or 15

        for rec in self:
            orders = rec.mantenimiento_ids.filtered(lambda m: m.state != 'cancelado')
            rec.mantenimiento_count = len(orders)

            # Correctivos o fallas en vía (no solo pinchazo) pendientes de aprobación empresarial
            pending_corr = orders.filtered(
                lambda m: (
                    m.maintenance_type == 'correctivo'
                    and m.state in ('programado', 'en_taller', 'por_aprobar')
                    and not (m.is_roadside_repair and m.is_puncture_only)
                )
            )
            rec.has_pending_corrective = bool(pending_corr)

            approved_prev = orders.filtered(
                lambda m: m.maintenance_type == 'preventivo' and m.state == 'aprobado'
            ).sorted(key=lambda m: (m.intervention_date or today_col, m.id), reverse=True)

            if approved_prev:
                last_p = approved_prev[0]
                rec.last_preventive_date = last_p.intervention_date
                rec.next_preventive_date = last_p.next_due_date
                rec.last_preventive_odometer = last_p.odometer or 0.0
                rec.next_preventive_odometer = last_p.next_due_km or 0.0
            else:
                rec.last_preventive_date = False
                rec.next_preventive_date = False
                rec.last_preventive_odometer = 0.0
                rec.next_preventive_odometer = 0.0

            if rec.has_pending_corrective:
                rec.preventive_status = 'bloqueado_correctivo'
            elif not rec.next_preventive_date:
                rec.preventive_status = 'sin_registro'
            else:
                days_left = (rec.next_preventive_date - today_col).days
                km_alert = False
                km_expired = False
                if cfg.enable_km_control and rec.next_preventive_odometer > 0 and rec.vehicle_id:
                    cur_odo = rec.vehicle_id.odometer or 0.0
                    if cur_odo >= rec.next_preventive_odometer:
                        km_expired = True
                    elif (rec.next_preventive_odometer - cur_odo) <= (cfg.alert_km_before or 0.0):
                        km_alert = True

                if days_left < 0 or km_expired:
                    rec.preventive_status = 'vencido'
                elif days_left <= alert_days or km_alert:
                    rec.preventive_status = 'por_vencer'
                else:
                    rec.preventive_status = 'al_dia'

    def _notify_km_maintenance_alert(self, current_odometer):
        """
        Envía alerta automática al supervisor cuando el odómetro cruza el umbral de alerta o vence el tope de km:
        1) Nota en el Chatter del vehículo.
        2) Actividad programada (campana/reloj) al supervisor sin duplicarla.
        3) Notificación emergente en tiempo real (bus.bus).
        """
        fallback_user = self.env.ref('base.user_admin', raise_if_not_found=False)
        today_col = datetime.now(COLOMBIA_TZ).date()

        for rec in self:
            supervisor = getattr(rec, 'supervisor_id', False) or fallback_user
            plate = rec.license_plate or rec.display_name
            due_km = int(rec.next_preventive_odometer or 0)
            cur_km = int(current_odometer or 0)
            remaining = due_km - cur_km

            if rec.preventive_status == 'vencido':
                title = _('Mantenimiento VENCIDO por Km: %s') % plate
                notif_type = 'danger'
                summary = _('URGENTE: Programar Mantenimiento Preventivo (%s)') % plate
                body = Markup(
                    '<p><strong>⚠️ ALERTA DE MANTENIMIENTO VENCIDO POR KILOMETRAJE</strong><br/>'
                    'Vehículo: <b>%(plate)s</b><br/>'
                    'Odómetro actual: <b>%(cur)s km</b> | Tope preventivo: <b>%(due)s km</b> '
                    '(excedido en <b>%(over)s km</b>).<br/>'
                    'Programa el ingreso al centro especializado para mantener la operación habilitada.</p>'
                ) % {
                    'plate': escape(plate),
                    'cur': f'{cur_km:,}',
                    'due': f'{due_km:,}',
                    'over': f'{abs(remaining):,}',
                }
                plain_msg = _('El vehículo %s alcanzó %s km (tope: %s km).') % (plate, f'{cur_km:,}', f'{due_km:,}')
            else:
                title = _('Mantenimiento Próximo por Km: %s') % plate
                notif_type = 'warning'
                summary = _('Programar Mantenimiento Preventivo (%s)') % plate
                body = Markup(
                    '<p><strong>🔔 ALERTA ANTICIPADA DE MANTENIMIENTO POR KILOMETRAJE</strong><br/>'
                    'Vehículo: <b>%(plate)s</b><br/>'
                    'Odómetro actual: <b>%(cur)s km</b> | Próximo preventivo: <b>%(due)s km</b> '
                    '(faltan <b>%(rem)s km</b>).<br/>'
                    'Programa la cita preventiva antes de alcanzar el tope.</p>'
                ) % {
                    'plate': escape(plate),
                    'cur': f'{cur_km:,}',
                    'due': f'{due_km:,}',
                    'rem': f'{max(0, remaining):,}',
                }
                plain_msg = _('Al vehículo %s le faltan %s km para mantenimiento preventivo.') % (plate, f'{max(0, remaining):,}')

            if hasattr(rec, 'message_post'):
                try:
                    with self.env.cr.savepoint():
                        rec.sudo().message_post(body=body, subtype_xmlid='mail.mt_note')
                except Exception:
                    _logger.exception('Error publicando alerta de km en Chatter de %s', plate)

            if supervisor and hasattr(rec, 'activity_schedule'):
                try:
                    existing_act = self.env['mail.activity'].sudo().search([
                        ('res_model', '=', rec._name),
                        ('res_id', '=', rec.id),
                        ('user_id', '=', supervisor.id),
                        ('summary', 'ilike', 'Mantenimiento Preventivo'),
                    ], limit=1)
                    if not existing_act:
                        with self.env.cr.savepoint():
                            rec.sudo().activity_schedule(
                                'mail.mail_activity_data_todo',
                                date_deadline=today_col,
                                summary=summary,
                                note=body,
                                user_id=supervisor.id,
                            )
                except Exception:
                    _logger.exception('Error creando actividad de alerta km para %s', plate)

            if supervisor and supervisor.partner_id and hasattr(self.env['bus.bus'], '_sendone'):
                try:
                    self.env['bus.bus'].sudo()._sendone(
                        supervisor.partner_id,
                        'simple_notification',
                        {
                            'title': title,
                            'message': plain_msg,
                            'type': notif_type,
                            'sticky': rec.preventive_status == 'vencido',
                        },
                    )
                except Exception:
                    _logger.exception('Error enviando notificación bus.bus de alerta km para %s', plate)

    def check_maintenance_dispatch_enabled(self):
        """
        Validador centralizado para FUEC y Planillas Diarias (Res. 315 y 378 de 2013).
        Devuelve (habilitado_bool, mensaje_error_o_ok).
        """
        self.ensure_one()
        cfg = self.env['gestion.mantenimiento.config'].get_active_config()
        today_col = datetime.now(COLOMBIA_TZ).date()
        plate = self.license_plate or self.display_name

        if cfg.block_dispatch_pending_corrective and self.has_pending_corrective:
            pending = self.mantenimiento_ids.filtered(
                lambda m: m.maintenance_type == 'correctivo' and m.state in ('programado', 'en_taller', 'por_aprobar')
            )[:1]
            return (
                False,
                _('BLOQUEADO POR MANTENIMIENTO (Art. 2 Res. 315/2013): El vehículo %(plate)s tiene una intervención correctiva '
                  'sin aprobación de la empresa (%(order)s). No puede ser despachado hasta ser validada.') % {
                    'plate': plate,
                    'order': pending.name if pending else 'Pendiente',
                },
            )

        if cfg.block_dispatch_missing_preventive and not self.next_preventive_date:
            return (
                False,
                _('BLOQUEADO POR MANTENIMIENTO (Art. 3 Res. 315/2013): El vehículo %(plate)s no registra '
                  'Mantenimiento Preventivo Bimestral aprobado.') % {'plate': plate},
            )

        if cfg.block_dispatch_expired_preventive and self.next_preventive_date and self.next_preventive_date < today_col:
            return (
                False,
                _('BLOQUEADO POR MANTENIMIENTO (Art. 3 Res. 315/2013): El Mantenimiento Preventivo Bimestral del vehículo '
                  '%(plate)s venció el %(date)s. Realiza y aprueba el preventivo para habilitar el despacho.') % {
                    'plate': plate,
                    'date': self.next_preventive_date.strftime('%d/%m/%Y'),
                },
            )

        if cfg.block_dispatch_km_exceeded and cfg.enable_km_control and self.next_preventive_odometer > 0 and self.vehicle_id:
            cur_odo = self.vehicle_id.odometer or 0.0
            if cur_odo >= self.next_preventive_odometer:
                return (
                    False,
                    _('BLOQUEADO POR KILOMETRAJE PREVENTIVO: El vehículo %(plate)s alcanzó %(cur)d km '
                      '(tope preventivo: %(due)d km).') % {
                        'plate': plate,
                        'cur': int(cur_odo),
                        'due': int(self.next_preventive_odometer),
                    },
                )

        return True, _('Mantenimiento al día.')

    # Acciones rápidas para el Control Bimestral de Flota y la pestaña Mantenimiento del Vehículo
    def action_create_preventive_order(self):
        """Abre un formulario nuevo de Mantenimiento Preventivo Bimestral prellenado con la placa y odómetro actual."""
        self.ensure_one()
        current_odo = self.vehicle_id.odometer if self.vehicle_id else 0.0
        return {
            'type': 'ir.actions.act_window',
            'name': _('Nuevo Preventivo Bimestral · %s') % (self.license_plate or self.display_name),
            'res_model': 'gestion.vehiculo.mantenimiento',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_expediente_id': self.id,
                'default_maintenance_type': 'preventivo',
                'default_contracted_by': 'empresa',
                'default_odometer': current_odo,
            },
        }

    def action_create_corrective_order(self):
        """Abre un formulario nuevo de Mantenimiento Correctivo / Falla en Vía prellenado con la placa y odómetro."""
        self.ensure_one()
        current_odo = self.vehicle_id.odometer if self.vehicle_id else 0.0
        return {
            'type': 'ir.actions.act_window',
            'name': _('Nuevo Correctivo · %s') % (self.license_plate or self.display_name),
            'res_model': 'gestion.vehiculo.mantenimiento',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_expediente_id': self.id,
                'default_maintenance_type': 'correctivo',
                'default_contracted_by': 'empresa',
                'default_odometer': current_odo,
            },
        }

    def action_open_mantenimientos(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Mantenimientos · %s') % (self.license_plate or self.display_name),
            'res_model': 'gestion.vehiculo.mantenimiento',
            'view_mode': 'list,kanban,form',
            'domain': [('expediente_id', '=', self.id)],
            'context': {'default_expediente_id': self.id},
        }

    def action_print_ficha_mantenimiento_pdf(self):
        self.ensure_one()
        return self.env.ref('gestion_mantenimiento_flota.action_report_ficha_mantenimiento_vehiculo').report_action(self)


class FleetVehicleOdometerMantenimientoInherit(models.Model):
    """Escucha en tiempo real cada nuevo odómetro (desde Planilla Diaria, Taller o Flota) para disparar alertas por km."""
    _inherit = 'fleet.vehicle.odometer'

    def _trigger_maintenance_km_check(self):
        vehicles = self.mapped('vehicle_id')
        if not vehicles:
            return
        cfg = self.env['gestion.mantenimiento.config'].get_active_config()
        if not cfg.enable_km_control:
            return

        expedientes = self.env['gestion.vehiculo'].sudo().search([
            ('vehicle_id', 'in', vehicles.ids),
            ('state', '=', 'activo'),
        ])
        for exp in expedientes:
            if not exp.next_preventive_odometer:
                continue
            old_status = exp.preventive_status
            exp._compute_maintenance_summary()
            new_status = exp.preventive_status

            if new_status != old_status and new_status in ('por_vencer', 'vencido'):
                cur_odo = exp.vehicle_id.odometer or 0.0
                exp._notify_km_maintenance_alert(cur_odo)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._trigger_maintenance_km_check()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'value' in vals or 'vehicle_id' in vals:
            self._trigger_maintenance_km_check()
        return res


class FuecMantenimientoBlockInherit(models.Model):
    """Conecta el candado legal de mantenimiento (Res. 315/2013) al flujo de validación y activación del FUEC."""
    _inherit = 'fuec.fuec'

    def _get_related_expediente_for_maintenance(self):
        self.ensure_one()
        exp = getattr(self, 'expediente_id', False)
        if exp:
            return exp
        veh = getattr(self, 'vehicle_id', False)
        if veh:
            return self.env['gestion.vehiculo'].sudo().search([('vehicle_id', '=', veh.id)], limit=1)
        return self.env['gestion.vehiculo']

    def _check_vehicle_and_documents(self):
        super()._check_vehicle_and_documents()
        for rec in self:
            if getattr(rec, 'state', '') in ('draft', 'cancel', 'cancelled', 'expired', 'relevado'):
                continue
            exp = rec._get_related_expediente_for_maintenance()
            if exp:
                ok, msg = exp.check_maintenance_dispatch_enabled()
                if not ok:
                    raise ValidationError(msg)

    def action_activate(self):
        for rec in self:
            exp = rec._get_related_expediente_for_maintenance()
            if exp:
                ok, msg = exp.check_maintenance_dispatch_enabled()
                if not ok:
                    raise ValidationError(msg)
        return super().action_activate()


class PlanillaMantenimientoBlockInherit(models.Model):
    """Conecta el candado legal de mantenimiento al inicio de jornada en Planilla Diaria (Backend y App /planilla)."""
    _inherit = 'gestion.planilla'

    @api.model
    def check_preoperacional_habilitado(self, expediente, target_date=None):
        ok, preop, msg = super().check_preoperacional_habilitado(expediente, target_date=target_date)
        if not ok:
            return ok, preop, msg
        if expediente:
            mnt_ok, mnt_msg = expediente.check_maintenance_dispatch_enabled()
            if not mnt_ok:
                return False, preop, mnt_msg
        return ok, preop, msg


class PreoperacionalMantenimientoInherit(models.Model):
    """Permite convertir un Preoperacional NO APTO en una Orden de Mantenimiento Correctivo con 1 clic."""
    _inherit = 'gestion.preoperacional'

    mantenimiento_id = fields.Many2one(
        comodel_name='gestion.vehiculo.mantenimiento',
        string='Orden Correctiva Generada',
        readonly=True,
    )

    def action_create_corrective_order(self):
        self.ensure_one()
        if self.mantenimiento_id:
            return {
                'type': 'ir.actions.act_window',
                'res_model': 'gestion.vehiculo.mantenimiento',
                'res_id': self.mantenimiento_id.id,
                'view_mode': 'form',
            }

        line_cmds = []
        raw_lines = getattr(self, 'linea_ids', False) or getattr(self, 'line_ids', False) or []
        for ln in raw_lines:
            status = getattr(ln, 'status', '') or getattr(ln, 'state', '') or getattr(ln, 'result', '')
            if status in ('malo', 'no_cumple', 'falla', 'fail'):
                item_name = ln.item_id.name if getattr(ln, 'item_id', False) else (getattr(ln, 'name', '') or _('Novedad Preoperacional'))
                obs = getattr(ln, 'notes', '') or getattr(ln, 'observation', '') or ''
                desc = f'{item_name}: {obs}'.strip(': ')
                line_cmds.append(Command.create({
                    'system_category': 'otro',
                    'action_type': 'reparacion',
                    'description': desc,
                }))

        if not line_cmds:
            line_cmds.append(Command.create({
                'system_category': 'otro',
                'action_type': 'reparacion',
                'description': _('Atención correctiva por preoperacional %s') % self.name,
            }))

        order = self.env['gestion.vehiculo.mantenimiento'].create({
            'expediente_id': self.expediente_id.id,
            'maintenance_type': 'correctivo',
            'contracted_by': 'empresa',
            'state': 'en_taller',
            'preoperacional_id': self.id,
            'linea_ids': line_cmds,
            'notes': _('Generada automáticamente desde el Preoperacional %s.') % self.name,
        })
        self.mantenimiento_id = order.id

        return {
            'type': 'ir.actions.act_window',
            'res_model': 'gestion.vehiculo.mantenimiento',
            'res_id': order.id,
            'view_mode': 'form',
        }
