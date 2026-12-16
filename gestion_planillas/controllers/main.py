# -*- coding: utf-8 -*-
import base64
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from odoo import Command, http, _
from odoo.exceptions import UserError, ValidationError
from odoo.http import request

from ..models.planilla import format_float_hhmm

_logger = logging.getLogger(__name__)

COLOMBIA_TZ = ZoneInfo('America/Bogota')
MAX_SUPPORT_BYTES = 5 * 1024 * 1024


def _now_colombia_float():
    """Devuelve (hora_float, texto_HH_MM, fecha_date) exacta del servidor en hora Colombia."""
    now_col = datetime.now(COLOMBIA_TZ)
    hour_float = round(now_col.hour + (now_col.minute / 60.0), 4)
    return hour_float, now_col.strftime('%H:%M'), now_col.date()


class PlanillaPortalController(http.Controller):
    """App Web Móvil en 2 pasos (Iniciar Labor -> Finalizar Labor) con captura automática de horas."""

    @http.route('/planilla/manifest.webmanifest', type='http', auth='public', website=False, csrf=False)
    def planilla_pwa_manifest(self):
        """Permite instalar el portal de planillas como App en la pantalla de inicio de Android/iOS."""
        manifest = {
            'name': 'Planilla Diaria Conductor',
            'short_name': 'Planilla Diaria',
            'start_url': '/planilla',
            'display': 'standalone',
            'background_color': '#0f172a',
            'theme_color': '#0f172a',
            'description': 'Registro automático de inicio y cierre de jornada para conductores.',
        }
        return request.make_response(
            json.dumps(manifest),
            headers=[('Content-Type', 'application/manifest+json; charset=utf-8')],
        )

    @http.route(['/planilla', '/planilla/<string:placa>'], type='http', auth='public', website=False, csrf=True)
    def planilla_form(self, placa=None, **kwargs):
        Preop = request.env['gestion.preoperacional'].sudo()

        clean_plate = Preop._normalize_plate(placa) if placa else ''
        expediente = Preop.find_active_expediente_by_plate(clean_plate) if clean_plate else False

        active_plates = request.env['gestion.vehiculo'].sudo().search(
            [('state', '=', 'activo')],
            order='license_plate asc',
        ).mapped('license_plate')
        active_plates = [p for p in active_plates if p]

        _now_flt, now_hhmm, today_col = _now_colombia_float()

        values = {
            'prefill_plate': expediente.license_plate if expediente else clean_plate,
            'active_plates': active_plates,
            'today_str': today_col.strftime('%d/%m/%Y'),
            'server_time_str': now_hhmm,
            'csrf_token': request.csrf_token(),
            'error_message': kwargs.get('error', ''),
        }
        return request.render('gestion_planillas.planilla_mobile_form', values)

    @http.route('/planilla/api/validate', type='http', auth='public', methods=['POST'], website=False, csrf=False)
    def planilla_validate_api(self, **kwargs):
        """Valida Placa, Preoperacional del día, Cédula y detecta si hay jornada 'en_curso' hoy."""
        try:
            payload = json.loads(request.httprequest.data.decode('utf-8') or '{}')
        except Exception:
            payload = kwargs

        Preop = request.env['gestion.preoperacional'].sudo()
        Planilla = request.env['gestion.planilla'].sudo()

        expediente = Preop.find_active_expediente_by_plate(payload.get('placa', ''))
        contacto = Preop.find_active_contacto_by_vat(payload.get('cedula', ''))
        _now_flt, now_hhmm, today_col = _now_colombia_float()

        preop_ok = False
        preop_msg = ''
        open_shift_data = {'has_open_shift': False}

        if expediente:
            preop_ok, _preop_rec, preop_msg = Planilla.check_preoperacional_habilitado(expediente, target_date=today_col)
            open_shift = Planilla.get_open_shift_today(expediente, target_date=today_col)
            if open_shift:
                open_shift_data = {
                    'has_open_shift': True,
                    'planilla_id': open_shift.id,
                    'planilla_ref': open_shift.name,
                    'hora_inicio_str': format_float_hhmm(open_shift.hora_inicio),
                    'km_inicial': int(open_shift.km_inicial or 0),
                    'driver_name': open_shift.driver_name or '',
                    'driver_vat': open_shift.driver_vat_input or (open_shift.contacto_id.vat if open_shift.contacto_id else ''),
                }

        response = {
            'server_time_str': now_hhmm,
            'vehicle_ok': bool(expediente),
            'vehicle_plate': expediente.license_plate if expediente else '',
            'vehicle_contrato': expediente.contrato_id.name if (expediente and expediente.contrato_id) else 'Sin contrato',
            'vehicle_supervisor': expediente.supervisor_id.name if (expediente and expediente.supervisor_id) else 'Sin supervisor',
            'last_odometer': int(expediente.vehicle_id.odometer or 0) if (expediente and expediente.vehicle_id) else 0,
            'preop_ok': preop_ok,
            'preop_msg': preop_msg,
            'driver_ok': bool(contacto),
            'driver_name': contacto.name if contacto else '',
            **open_shift_data,
        }
        return request.make_json_response(response)

    @http.route('/planilla/start', type='http', auth='public', methods=['POST'], website=False, csrf=True)
    def planilla_start_shift(self, **post):
        """PASO 1: Botón 'Iniciar Labor' — registra automáticamente la hora exacta del servidor y km inicial."""
        Preop = request.env['gestion.preoperacional'].sudo()
        Planilla = request.env['gestion.planilla'].sudo()

        plate_input = (post.get('placa') or '').strip()
        vat_input = (post.get('cedula') or '').strip()

        try:
            expediente = Preop.find_active_expediente_by_plate(plate_input)
            if not expediente:
                return self.planilla_form(
                    placa=plate_input,
                    error=_('No se encontró un vehículo ACTIVO con la placa "%s".') % plate_input,
                )

            now_float, now_hhmm, today_col = _now_colombia_float()

            preop_ok, preop_rec, preop_msg = Planilla.check_preoperacional_habilitado(expediente, target_date=today_col)
            if not preop_ok:
                return self.planilla_form(placa=expediente.license_plate, error=preop_msg)

            existing_open = Planilla.get_open_shift_today(expediente, target_date=today_col)
            if existing_open:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('Ya tienes una jornada EN CURSO iniciada a las %s. Registra ahora tu salida.') % format_float_hhmm(existing_open.hora_inicio),
                )

            contacto = Preop.find_active_contacto_by_vat(vat_input)
            if not contacto:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('No se encontró un conductor ACTIVO con la cédula "%s" en Gestión Contactos.') % vat_input,
                )

            try:
                km_inicial = float((post.get('km_inicial') or '0').strip())
            except ValueError:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('El Kilometraje Inicial debe ser un número válido.'),
                )

            last_odo = expediente.vehicle_id.odometer or 0.0
            if km_inicial < last_odo:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('El Kilometraje Inicial (%s km) no puede ser menor al último odómetro registrado (%s km).') % (
                        int(km_inicial), int(last_odo)
                    ),
                )

            record = Planilla.create({
                'date': today_col,
                'expediente_id': expediente.id,
                'contrato_id': expediente.contrato_id.id if expediente.contrato_id else False,
                'preoperacional_id': preop_rec.id if preop_rec else False,
                'driver_vat_input': vat_input,
                'contacto_id': contacto.id,
                'hora_inicio': now_float,
                'hora_salida': 0.0,
                'km_inicial': km_inicial,
                'km_final': 0.0,
                'state': 'en_curso',
                'origin': 'web',
            })

            return request.render('gestion_planillas.planilla_mobile_success', {
                'planilla': record,
                'step_mode': 'started',
                'stamped_time': now_hhmm,
            })

        except (ValidationError, UserError) as err:
            request.env.cr.rollback()
            return self.planilla_form(placa=plate_input, error=str(err))
        except Exception as exc:
            request.env.cr.rollback()
            _logger.exception('Error iniciando labor en planilla web para placa %s', plate_input)
            return self.planilla_form(
                placa=plate_input,
                error=_('Ocurrió un error al iniciar la labor (%s). Intenta de nuevo.') % str(exc),
            )

    @http.route('/planilla/finish', type='http', auth='public', methods=['POST'], website=False, csrf=True)
    def planilla_finish_shift(self, **post):
        """PASO 2: Botón 'Finalizar Labor' — estampa automáticamente hora de salida, km final y liquida tarifas."""
        Preop = request.env['gestion.preoperacional'].sudo()
        Planilla = request.env['gestion.planilla'].sudo()

        plate_input = (post.get('placa') or '').strip()
        vat_input = (post.get('cedula') or '').strip()

        try:
            expediente = Preop.find_active_expediente_by_plate(plate_input)
            if not expediente:
                return self.planilla_form(
                    placa=plate_input,
                    error=_('No se encontró un vehículo ACTIVO con la placa "%s".') % plate_input,
                )

            now_float, now_hhmm, today_col = _now_colombia_float()
            open_shift = Planilla.get_open_shift_today(expediente, target_date=today_col)
            if not open_shift:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('No se encontró una jornada abierta (En Curso) para hoy en esta placa.'),
                )

            contacto = Preop.find_active_contacto_by_vat(vat_input)
            if not contacto:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('Verifica tu cédula de conductor registrada en Gestión Contactos.'),
                )

            try:
                km_final = float((post.get('km_final') or '0').strip())
            except ValueError:
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('El Kilometraje Final debe ser un número válido.'),
                )

            if km_final < (open_shift.km_inicial or 0.0):
                return self.planilla_form(
                    placa=expediente.license_plate,
                    error=_('El Kilometraje Final (%s km) no puede ser menor al Kilometraje Inicial (%s km).') % (
                        int(km_final), int(open_shift.km_inicial)
                    ),
                )

            signature_b64 = False
            sig_data = (post.get('driver_signature') or '').strip()
            if sig_data and ',' in sig_data:
                signature_b64 = sig_data.split(',', 1)[1]

            att_commands = []
            support_file = request.httprequest.files.get('support_photo')
            if support_file and support_file.filename:
                raw_bytes = support_file.read(MAX_SUPPORT_BYTES + 1)
                if raw_bytes and len(raw_bytes) <= MAX_SUPPORT_BYTES:
                    att = request.env['ir.attachment'].sudo().create({
                        'name': support_file.filename,
                        'datas': base64.b64encode(raw_bytes),
                        'res_model': 'gestion.planilla',
                        'res_id': open_shift.id,
                    })
                    att_commands.append(Command.link(att.id))

            finish_vals = {
                'hora_salida': now_float,
                'km_final': km_final,
                'is_special_trip': post.get('is_special_trip') == '1',
                'observations': (post.get('observations') or '').strip() or open_shift.observations,
                'driver_signature': signature_b64 or open_shift.driver_signature,
                'state': 'enviada',
            }
            if att_commands:
                finish_vals['support_attachment_ids'] = att_commands

            open_shift.action_finish_from_portal(finish_vals)

            return request.render('gestion_planillas.planilla_mobile_success', {
                'planilla': open_shift,
                'step_mode': 'finished',
                'stamped_time': now_hhmm,
            })

        except (ValidationError, UserError) as err:
            request.env.cr.rollback()
            return self.planilla_form(placa=plate_input, error=str(err))
        except Exception as exc:
            request.env.cr.rollback()
            _logger.exception('Error finalizando labor en planilla web para placa %s', plate_input)
            return self.planilla_form(
                placa=plate_input,
                error=_('Ocurrió un error al finalizar la labor (%s). Intenta de nuevo.') % str(exc),
            )
