use std::sync::atomic::{AtomicU64, Ordering};

#[derive(Default)]
pub struct SolverMetrics {
    pub solve_target_total: AtomicU64,
    pub solve_target_cache_hits: AtomicU64,
    pub solve_spot_total: AtomicU64,
    pub solve_spot_cache_hits: AtomicU64,
    pub simulate_total: AtomicU64,
    pub solve_errors_total: AtomicU64,
    pub solve_duration_us_sum: AtomicU64,
}

impl SolverMetrics {
    pub fn render_prometheus(&self, cache_entries: u64, loaded_maps: usize) -> String {
        format!(
            "# HELP dvalo_solve_target_total Total target-first sweep requests.\n\
             # TYPE dvalo_solve_target_total counter\n\
             dvalo_solve_target_total {}\n\
             # HELP dvalo_solve_target_cache_hits Total target-first cache hits.\n\
             # TYPE dvalo_solve_target_cache_hits counter\n\
             dvalo_solve_target_cache_hits {}\n\
             # HELP dvalo_solve_spot_total Total stand-first solve requests.\n\
             # TYPE dvalo_solve_spot_total counter\n\
             dvalo_solve_spot_total {}\n\
             # HELP dvalo_solve_spot_cache_hits Total stand-first cache hits.\n\
             # TYPE dvalo_solve_spot_cache_hits counter\n\
             dvalo_solve_spot_cache_hits {}\n\
             # HELP dvalo_simulate_total Total forward simulation requests.\n\
             # TYPE dvalo_simulate_total counter\n\
             dvalo_simulate_total {}\n\
             # HELP dvalo_solve_errors_total Total failed solve requests.\n\
             # TYPE dvalo_solve_errors_total counter\n\
             dvalo_solve_errors_total {}\n\
             # HELP dvalo_solve_duration_seconds_sum Cumulative uncached solve compute seconds.\n\
             # TYPE dvalo_solve_duration_seconds_sum counter\n\
             dvalo_solve_duration_seconds_sum {:.6}\n\
             # HELP dvalo_cache_entries Active spatial cache entries.\n\
             # TYPE dvalo_cache_entries gauge\n\
             dvalo_cache_entries {}\n\
             # HELP dvalo_loaded_maps In-memory collision maps loaded.\n\
             # TYPE dvalo_loaded_maps gauge\n\
             dvalo_loaded_maps {}\n",
            self.solve_target_total.load(Ordering::Relaxed),
            self.solve_target_cache_hits.load(Ordering::Relaxed),
            self.solve_spot_total.load(Ordering::Relaxed),
            self.solve_spot_cache_hits.load(Ordering::Relaxed),
            self.simulate_total.load(Ordering::Relaxed),
            self.solve_errors_total.load(Ordering::Relaxed),
            self.solve_duration_us_sum.load(Ordering::Relaxed) as f64 / 1_000_000.0,
            cache_entries,
            loaded_maps
        )
    }
}
