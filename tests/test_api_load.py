"""Check that many Toolkit requests at once do not get lost.

A PVE API worker closes connections that wait too long while it is busy.
Bridge.pm therefore limits how long calls that waited together may take.
The first tests replace the event loop with a small stand-in. The last ones
use the real web server of PVE and are skipped without it: unpack
libpve-http-server-perl and libpve-common-perl into one folder and set
PVE_HTTP_TEST_PERL to its usr/share/perl5 (tests/README.md).
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import time
import unittest

from test_native_api_routes import perl
from tools.api_load_check import Load, api_server, ask

PVE_LIB = os.environ.get('PVE_HTTP_TEST_PERL')

# The clock and the event loop are replaced. Each number in @ARGV is a call
# of that many seconds, "idle" lets the event loop run, "die" is a failure.
BATCH = r'''
use JSON::PP;
use Time::HiRes ();
our ($clock, @later) = (100);
BEGIN { no warnings 'redefine';
    *Time::HiRes::clock_gettime = sub { $clock }; }
sub AnyEvent::postpone { push @later, @_ }
require PVE::PVEToolkit::Bridge;
my $code = PVE::PVEToolkit::Bridge::limited(sub {
    my ($seconds) = @_;
    die { code => 418 } if $seconds eq 'die';
    $clock += $seconds;
    return "ran $seconds";
});
my @results;
for my $step (@ARGV) {
    if ($step eq 'idle') { $_->() for splice(@later); next; }
    my $result = eval { $code->($step) };
    push @results, $result // $@->{code};
}
print encode_json(\@results);
'''

WITHOUT_LOOP = r'''
require PVE::PVEToolkit::Bridge;
$PVE::PVEToolkit::Bridge::BATCH_LIMIT = -1;
my $code = PVE::PVEToolkit::Bridge::limited(sub { return $_[0] });
print '[', join(',', map { $code->($_) } 1 .. 3), ']';
'''


class BatchLimit(unittest.TestCase):
    """Rules for calls that one worker handles without a pause."""

    def test_calls_run_until_the_next_one_would_take_too_long(self):
        self.assertEqual(perl(BATCH, '2', '2', '2'), ['ran 2', 'ran 2', 503])

    def test_one_long_call_always_runs(self):
        self.assertEqual(perl(BATCH, '20', '1', 'idle', '20'),
                         ['ran 20', 503, 'ran 20'])

    def test_refusals_do_not_extend_the_batch(self):
        self.assertEqual(perl(BATCH, '4', '1', '1', 'idle', '1', '1'),
                         ['ran 4', 503, 503, 'ran 1', 'ran 1'])

    def test_error_of_the_call_is_passed_on(self):
        self.assertEqual(perl(BATCH, 'die', '1'), [418, 'ran 1'])

    def test_command_line_has_no_limit(self):
        self.assertEqual(perl(WITHOUT_LOOP), [1, 2, 3])


class ProtectedMethods(unittest.TestCase):
    """Which methods of the Toolkit root class get the limit."""

    def test_only_protected_methods_with_code_are_wrapped(self):
        source = Path(__file__).resolve().parents[1].joinpath(
            'source/pve9/pve-toolkit-core/usr/share/perl5/PVE/API2/'
            'PVEToolkit.pm').read_text()
        start = source.index('sub register_method {')
        method = source[start:source.index('\n}\n', start) + 3]
        rows = perl(r'''
            use JSON::PP;
            use PVE::RESTHandler;
            use PVE::PVEToolkit::Bridge;
            no warnings 'redefine';
            *PVE::PVEToolkit::Bridge::limited = sub { return 'limited' };
            package Root; our @ISA = ('PVE::RESTHandler');
        ''' + method + r'''
            package main;
            Root->register_method({ code => 'plain', protected => 1 });
            Root->register_method({ code => 'plain' });
            Root->register_method({ subclass => 'Other' });
            print encode_json([map { $_->{code} } @PVE::RESTHandler::REGISTERED]);
        ''')
        self.assertEqual(rows, ['limited', 'plain', None])


@unittest.skipUnless(PVE_LIB, 'PVE_HTTP_TEST_PERL is not set')
class RealServer(unittest.TestCase):
    """One worker of the real web server and one request that comes late."""

    def answers(self, limit):
        """Connect six clients to a busy worker; the last one sends later.

        The first request keeps the worker busy while the others connect, so
        it always accepts them together. Without it, the result would depend
        on how fast each client connects.
        """
        delays = [0, 0, 0, 0, 0, 1.5]
        with api_server(Path(PVE_LIB), Load(1.2, limit, workers=1)) as port, \
                ThreadPoolExecutor(len(delays) + 1) as pool:
            first = pool.submit(ask, port, 0)
            time.sleep(0.3)
            others = list(pool.map(lambda delay: ask(port, delay), delays))
            return [first.result(), *others]

    def test_waiting_request_is_lost_without_the_limit(self):
        self.assertIn('lost', self.answers(0))

    def test_every_request_is_answered_with_the_limit(self):
        answers = self.answers(4.5)
        self.assertNotIn('lost', answers)
        self.assertLessEqual(set(answers), {'200', '503'})


if __name__ == '__main__':
    unittest.main()
