//! The table form of a PSO body, GTA VI's: read into an instance, laid out again, and its strings and values written back.

#[cfg(feature = "gta6")]
mod canonical;
pub mod form;
#[cfg(test)]
mod form_depth;
#[cfg(feature = "gta6")]
pub(crate) mod layout;
#[cfg(feature = "gta6")]
pub mod strings;
#[cfg(feature = "gta6")]
mod values;
