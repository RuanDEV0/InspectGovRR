"""Falha de coleta no terminal: só a classe do erro, nunca o texto, que pode trazer URL ou dados do banco."""

from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

SECRET = 'postgres://usuario:senha@banco.interno/base?cpf=12345678909'
# comando -> função que falha dentro dele
COMMANDS = {
    'sync_dailies': 'diarias.management.commands.sync_dailies.sync_dailies',
    'sync_payments': 'pagamentos.management.commands.sync_payments.sync_payments',
    'sync_contracts': 'contratos.management.commands.sync_contracts.sync_contracts',
    'sync_payroll': 'remuneracoes.management.commands.sync_payroll.sync_payroll',
    'sync_revenue': 'receita_arrecadada.management.commands.sync_revenue.sync_revenue',
    'sync_fiplan': 'integrations.management.commands.sync_fiplan.run_sync',
    'bootstrap_initial_data': 'integrations.management.commands.bootstrap_initial_data.initial_load_lock',
}


@override_settings(FIPLAN_USERNAME='usuario', FIPLAN_PASSWORD='senha')
class CommandFailureTests(SimpleTestCase):
    def test_unexpected_failure_reports_only_the_error_class(self):
        for command, target in COMMANDS.items():
            output = StringIO()
            with self.subTest(command=command), patch(target, side_effect=ConnectionError(SECRET)):
                with self.assertRaises(CommandError) as caught:
                    call_command(command, stdout=output, stderr=output)
                self.assertIn('ConnectionError', str(caught.exception))
                self.assertTrue(caught.exception.__suppress_context__)
                self.assertNotIn('senha', str(caught.exception) + output.getvalue())
