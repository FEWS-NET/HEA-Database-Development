from django.core.management.base import BaseCommand, CommandError

from baseline.geography import (
    DEFAULT_SIMPLIFY_TOLERANCE,
    SimplifyStrategy,
    simplify_livelihood_zone_baseline_geographies,
)


class Command(BaseCommand):
    """
    Populate LivelihoodZoneBaseline.simplified_geography, the display-only geography served in the GeoJSON API.
    """

    help = "Simplify the Livelihood Zone Baseline geographies used for display (HEA-1312)."

    def add_arguments(self, parser):
        """
        Add the command line arguments.
        """
        parser.add_argument(
            "--tolerance",
            type=float,
            default=DEFAULT_SIMPLIFY_TOLERANCE,
            help=f"Simplification tolerance in degrees (default {DEFAULT_SIMPLIFY_TOLERANCE}).",
        )
        parser.add_argument(
            "--strategy",
            choices=[strategy.value for strategy in SimplifyStrategy],
            help="Use only this strategy instead of falling back from the best one the database supports.",
        )

    def handle(self, *args, **options):
        """
        Simplify the geographies and report the outcome.
        """
        if options["tolerance"] <= 0:
            raise CommandError("--tolerance must be greater than 0")
        strategies = [SimplifyStrategy(options["strategy"])] if options["strategy"] else None
        result = simplify_livelihood_zone_baseline_geographies(tolerance=options["tolerance"], strategies=strategies)
        for strategy, error in result.failed_strategies.items():
            self.stderr.write(self.style.WARNING(f"Strategy {strategy} is not available: {error.strip()}"))
        self.stdout.write(
            self.style.SUCCESS(
                f"Simplified {result.baselines} geographies in {result.layers} layers using {result.strategy} "
                f"(tolerance {result.tolerance}): {result.updated} updated, {result.cleared} cleared."
            )
        )
